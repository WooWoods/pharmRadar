export type AgentRole = 'system' | 'user' | 'assistant';

export interface AgentMessage {
  role: AgentRole;
  content: string;
}

/** One process-log line; every step carries all five fields. */
export interface AgentStep {
  phase: string;
  action: string;
  basis: string;
  result: string;
  next: string;
}

export type AgentToolStatus = 'running' | 'ok' | 'error';

export interface AgentToolEvent {
  ref: string;
  name: string;
  args: Record<string, unknown>;
  status: AgentToolStatus;
  rows?: number;
  ms?: number;
  error?: string;
}

export interface ArtifactColumn {
  key: string;
  label: string;
  align: 'left' | 'right';
}

export type ArtifactCell = string | number | boolean | null | string[];

export interface TableArtifact {
  id: string;
  type: 'table';
  title: string;
  columns: ArtifactColumn[];
  rows: Record<string, ArtifactCell>[];
  note: string;
  source_refs: string[];
}

export interface ChartPoint {
  name: string;
  value: number;
  emphasized: boolean;
}

export interface ChartSpec {
  /** `hbar` ranks categories; `bar` is for ordered categories such as years. */
  kind: 'bar' | 'hbar';
  category_label: string;
  value_label: string;
  series: ChartPoint[];
}

export interface ChartArtifact {
  id: string;
  type: 'chart';
  title: string;
  chart: ChartSpec;
  note: string;
  source_refs: string[];
}

export type Artifact = TableArtifact | ChartArtifact;

export type AgentStopReason = 'completed' | 'max_steps' | 'wall_clock' | 'max_rework';

export interface AgentDone {
  stop_reason: AgentStopReason;
  steps: number;
  elapsed_ms: number;
  artifacts: number;
  prompt_version: string;
  usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
}

export interface AgentError {
  code: string;
  message: string;
}

export type AgentEvent =
  | { step: AgentStep }
  | { tool: AgentToolEvent }
  | { artifact: Artifact }
  | { delta: string }
  | { done: AgentDone }
  | { error: AgentError };

/** What a message remembers about one artifact, enough to render its card. */
export interface AgentArtifactRef {
  id: string;
  kind: 'table' | 'chart';
  title: string;
  rows: number;
  columns: number;
}

/** Progress of one run, as shown under the assistant message in the chat. */
export interface AgentRunRecord {
  steps: AgentStep[];
  tools: AgentToolEvent[];
  artifacts: AgentArtifactRef[];
  done?: AgentDone;
}
