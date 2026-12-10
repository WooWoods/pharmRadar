import type { AgentRunRecord } from '../agent/types';

export type ChatRole = 'system' | 'user' | 'assistant';

export type AttachmentKind = 'text' | 'pdf' | 'word' | 'excel' | 'image' | 'unknown';

export interface Attachment {
  id: string;
  name: string;
  kind: AttachmentKind;
  mimeType: string;
  size: number;
  status: 'loading' | 'ready' | 'error';
  /** Extracted plain text of a text or document file. */
  text?: string;
  /** Base64 data URL of an image. Never persisted to localStorage. */
  dataUrl?: string;
  /** Short description shown next to the file name, e.g. "12 页 · 8,312 字". */
  summary?: string;
  error?: string;
}

export interface ChatMessage {
  role: ChatRole;
  content: string;
  attachments?: Attachment[];
  /** Set on assistant messages produced by an agent run. */
  agent?: AgentRunRecord;
}

export interface ChatError {
  code: string;
  message: string;
}
