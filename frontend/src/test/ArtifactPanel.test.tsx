import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ArtifactPanel } from '../components/agent/ArtifactPanel';
import { AgentWorkspaceProvider } from '../components/agent/workspace';
import { INERT_WORKSPACE, WorkspaceContext } from '../components/agent/workspaceContext';
import type { TableArtifact } from '../components/agent/types';

function setViewport(width: number): void {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: width });
  window.dispatchEvent(new Event('resize'));
}

function renderPanel() {
  return render(
    <AgentWorkspaceProvider>
      <ArtifactPanel variant="rail" />
    </AgentWorkspaceProvider>,
  );
}

describe('ArtifactPanel', () => {
  beforeEach(() => {
    localStorage.clear();
    setViewport(1024);
  });

  it('explains how to get a table while there is none', () => {
    renderPanel();
    expect(screen.getByLabelText('数据产出')).toBeInTheDocument();
    expect(screen.getByText(/在对话区打开「Agent 制表」/)).toBeInTheDocument();
  });

  it('never squeezes the main content below its minimum', () => {
    setViewport(1280);
    renderPanel();
    // 1280 - sidebar 208 - chat rail 390 - main minimum 360 leaves less than the
    // panel minimum, so the panel takes its minimum width.
    expect(screen.getByLabelText('数据产出')).toHaveStyle({ width: '420px' });
  });

  it('uses the remembered width when the window has room for it', () => {
    localStorage.setItem('pharmradar.agent.panelWidth', '640');
    setViewport(1920);
    renderPanel();
    expect(screen.getByLabelText('数据产出')).toHaveStyle({ width: '640px' });
  });

  it('resizes with the keyboard and stays within the available width', () => {
    setViewport(1440);
    renderPanel();
    const separator = screen.getByRole('separator', { name: '调整产出面板宽度' });
    // 1440 - 208 - 390 - 360 = 482 available, so the 560 default is capped.
    expect(screen.getByLabelText('数据产出')).toHaveStyle({ width: '482px' });

    fireEvent.keyDown(separator, { key: 'ArrowRight' });
    expect(screen.getByLabelText('数据产出')).toHaveStyle({ width: '466px' });

    fireEvent.keyDown(separator, { key: 'ArrowLeft' });
    fireEvent.keyDown(separator, { key: 'ArrowLeft' });
    expect(screen.getByLabelText('数据产出')).toHaveStyle({ width: '482px' });
  });
});

describe('ArtifactPanel with several artifacts', () => {
  const first: TableArtifact = {
    id: 'a',
    type: 'table',
    title: '第一张表',
    columns: [{ key: 'name', label: '名称', align: 'left' }],
    rows: [{ name: 'Alpha' }],
    note: '口径 A。',
    source_refs: ['t1'],
  };
  const second: TableArtifact = {
    ...first,
    id: 'b',
    title: '第二张表',
    rows: [{ name: 'Beta' }],
    note: '口径 B。',
  };

  function renderWith(activeId: string) {
    const showArtifact = vi.fn();
    render(
      <WorkspaceContext.Provider value={{ ...INERT_WORKSPACE, artifacts: [first, second], activeId, showArtifact }}>
        <ArtifactPanel variant="rail" />
      </WorkspaceContext.Provider>,
    );
    return { showArtifact };
  }

  beforeEach(() => {
    localStorage.clear();
    setViewport(1920);
  });

  it('shows only the picked artifact and counts them', () => {
    renderWith('b');

    expect(screen.getByRole('heading', { name: '第二张表' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '第一张表' })).not.toBeInTheDocument();
    expect(screen.getByText('Beta')).toBeInTheDocument();
    expect(screen.queryByText('Alpha')).not.toBeInTheDocument();
    expect(screen.getByText('2 / 2 · 2 张表')).toBeInTheDocument();
  });

  it('falls back to the newest artifact when the picked one is gone', () => {
    renderWith('missing');

    expect(screen.getByRole('heading', { name: '第二张表' })).toBeInTheDocument();
  });

  it('steps between artifacts with the header buttons', () => {
    const { showArtifact } = renderWith('b');

    expect(screen.getByRole('button', { name: '上一个产出' })).toBeEnabled();
    expect(screen.getByRole('button', { name: '下一个产出' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '上一个产出' }));

    expect(showArtifact).toHaveBeenCalledWith('a');
  });
});
