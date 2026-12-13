import { Bot, Eraser, PanelRightClose, Paperclip, Send, Settings2, Square, Table2, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useChatStatus } from '../../hooks/usePharmQueries';
import { useLocale } from '../../i18n/localeContext';
import { AgentStreamError, runAgent } from '../agent/agentApi';
import { useAgentWorkspace } from '../agent/workspaceContext';
import type { AgentMessage, AgentRunRecord, AgentStopReason } from '../agent/types';
import { AttachmentChip } from './AttachmentChip';
import { ChatStreamError, isAbortError, streamChat } from './chatApi';
import { ErrorMessageItem } from './ErrorMessageItem';
import { ACCEPTED_FILE_TYPES, detectKind, parseFile } from './fileParser';
import { MessageItem } from './MessageItem';
import { toRequestMessages } from './requestMessages';
import { SystemRoleSettings } from './SystemRoleSettings';
import type { Attachment, ChatError, ChatMessage } from './types';

const STORAGE_KEYS = {
  messages: 'pharmradar.chat.messages',
  systemRole: 'pharmradar.chat.systemRole',
  temperature: 'pharmradar.chat.temperature',
  agentMode: 'pharmradar.chat.agentMode',
} as const;

const MAX_HISTORY_MESSAGES = 40;
const MAX_AGENT_HISTORY = 10;
const MAX_STORED_AGENT_EVENTS = 40;
const MAX_ATTACHMENTS = 5;
const DEFAULT_TEMPERATURE = 0.6;
const STICK_THRESHOLD_PX = 48;

const DEFAULT_SYSTEM_ROLE =
  '你是 PharmRadar 的抗癌药研发情报助手。回答应准确、简洁，使用中文；' +
  '涉及药物、靶点、临床试验或监管信息时，给出关键事实，并提示不确定性。';

const EXAMPLE_PROMPTS = [
  '总结 EGFR 靶点的主要耐药机制',
  'PD-1 抑制剂一线治疗 NSCLC 有哪些关键试验？',
  'RECIST 1.1 中部分缓解（PR）的判定标准是什么？',
];

const AGENT_EXAMPLE_PROMPTS = [
  '按模态汇总药物，出统计表',
  '比较 Pembrolizumab、Carboplatin、Osimertinib',
  '列出 PDCD1 靶点的药物及各自的试验数',
];

const ATTACHMENT_KINDS: ReadonlySet<string> = new Set([
  'text',
  'pdf',
  'word',
  'excel',
  'image',
  'unknown',
]);

function isChatMessage(value: unknown): value is ChatMessage {
  if (!value || typeof value !== 'object') return false;
  const { role, content, attachments } = value as Record<string, unknown>;
  return (
    (role === 'user' || role === 'assistant') &&
    typeof content === 'string' &&
    (attachments === undefined || Array.isArray(attachments))
  );
}

/** Keep only the fields that are safe to restore from localStorage. */
function restoreAttachment(value: unknown): Attachment | null {
  if (!value || typeof value !== 'object') return null;
  const record = value as Record<string, unknown>;
  if (typeof record.id !== 'string' || typeof record.name !== 'string') return null;
  const kind = typeof record.kind === 'string' && ATTACHMENT_KINDS.has(record.kind) ? record.kind : 'unknown';
  return {
    id: record.id,
    name: record.name,
    kind: kind as Attachment['kind'],
    mimeType: typeof record.mimeType === 'string' ? record.mimeType : '',
    size: typeof record.size === 'number' ? record.size : 0,
    status: record.status === 'error' ? 'error' : 'ready',
    text: typeof record.text === 'string' ? record.text : undefined,
    summary: typeof record.summary === 'string' ? record.summary : undefined,
    error: typeof record.error === 'string' ? record.error : undefined,
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object';
}

/** Keep only the agent progress fields that are safe to restore from localStorage. */
function restoreAgentRecord(value: unknown): AgentRunRecord | undefined {
  if (!isRecord(value)) return undefined;
  const { steps, tools, artifacts, done } = value;
  if (!Array.isArray(steps) || !Array.isArray(tools) || !Array.isArray(artifacts)) return undefined;
  const record: AgentRunRecord = {
    steps: steps
      .filter(
        (step): step is AgentRunRecord['steps'][number] =>
          isRecord(step) &&
          typeof step.phase === 'string' &&
          typeof step.action === 'string' &&
          typeof step.basis === 'string' &&
          typeof step.result === 'string' &&
          typeof step.next === 'string',
      )
      .slice(-MAX_STORED_AGENT_EVENTS),
    tools: tools
      .filter(
        (tool): tool is AgentRunRecord['tools'][number] =>
          isRecord(tool) &&
          typeof tool.ref === 'string' &&
          typeof tool.name === 'string' &&
          (tool.status === 'running' || tool.status === 'ok' || tool.status === 'error'),
      )
      .slice(-MAX_STORED_AGENT_EVENTS),
    artifacts: artifacts
      .filter(
        (artifact): artifact is AgentRunRecord['artifacts'][number] =>
          isRecord(artifact) &&
          (artifact.kind === 'table' || artifact.kind === 'chart') &&
          typeof artifact.id === 'string' &&
          typeof artifact.title === 'string' &&
          typeof artifact.rows === 'number' &&
          typeof artifact.columns === 'number',
      )
      .slice(-MAX_STORED_AGENT_EVENTS),
  };
  // A run interrupted by a reload has no `done`; nothing to restore but the log.
  if (
    isRecord(done) &&
    typeof done.stop_reason === 'string' &&
    typeof done.steps === 'number' &&
    typeof done.elapsed_ms === 'number' &&
    typeof done.artifacts === 'number'
  ) {
    const usage = isRecord(done.usage) ? done.usage : {};
    const tokens = (key: string): number => (typeof usage[key] === 'number' ? usage[key] : 0);
    record.done = {
      stop_reason: done.stop_reason as AgentStopReason,
      steps: done.steps,
      elapsed_ms: done.elapsed_ms,
      artifacts: done.artifacts,
      prompt_version: typeof done.prompt_version === 'string' ? done.prompt_version : '',
      usage: {
        prompt_tokens: tokens('prompt_tokens'),
        completion_tokens: tokens('completion_tokens'),
        total_tokens: tokens('total_tokens'),
      },
    };
  }
  return record;
}

function restoreMessage(message: ChatMessage): ChatMessage {
  const agent = restoreAgentRecord(message.agent);
  const base: ChatMessage = agent ? { ...message, agent } : { ...message, agent: undefined };
  if (!message.attachments) return base;
  const attachments = message.attachments.map(restoreAttachment).filter((item): item is Attachment => item !== null);
  return attachments.length > 0 ? { ...base, attachments } : { role: base.role, content: base.content, agent };
}

function loadMessages(): ChatMessage[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEYS.messages);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter(isChatMessage).map(restoreMessage) : [];
  } catch {
    return [];
  }
}

/** Image data is left out of storage: base64 pictures would fill the quota at once. */
function toStorableMessage(message: ChatMessage, keepText: boolean): ChatMessage {
  if (!message.attachments) return message;
  const attachments = message.attachments.map((attachment) => {
    if (attachment.kind === 'image') {
      return {
        id: attachment.id,
        name: attachment.name,
        kind: attachment.kind,
        mimeType: attachment.mimeType,
        size: attachment.size,
        status: attachment.status,
        summary: attachment.summary,
        error: attachment.error,
      };
    }
    return keepText ? attachment : { ...attachment, text: undefined };
  });
  return { ...message, attachments };
}

function saveMessages(messages: ChatMessage[]): void {
  const full = messages.map((message) => toStorableMessage(message, true));
  try {
    localStorage.setItem(STORAGE_KEYS.messages, JSON.stringify(full));
  } catch {
    // Quota exceeded: keep the conversation without the extracted document text.
    try {
      localStorage.setItem(
        STORAGE_KEYS.messages,
        JSON.stringify(messages.map((message) => toStorableMessage(message, false))),
      );
    } catch {
      // Storage unavailable: the conversation simply is not persisted.
    }
  }
}

function newId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

function loadSystemRole(): string {
  try {
    return localStorage.getItem(STORAGE_KEYS.systemRole) ?? DEFAULT_SYSTEM_ROLE;
  } catch {
    return DEFAULT_SYSTEM_ROLE;
  }
}

function loadTemperature(): number {
  try {
    const parsed = Number.parseFloat(localStorage.getItem(STORAGE_KEYS.temperature) ?? '');
    return Number.isFinite(parsed) && parsed >= 0 && parsed <= 2 ? parsed : DEFAULT_TEMPERATURE;
  } catch {
    return DEFAULT_TEMPERATURE;
  }
}

function saveToStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage quota or private mode: the setting simply is not persisted.
  }
}

function loadAgentMode(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEYS.agentMode) === 'true';
  } catch {
    return false;
  }
}

/** The agent takes plain text only; attachment-only turns carry nothing to send. */
function toAgentMessages(messages: ChatMessage[]): AgentMessage[] {
  return messages
    .filter((message) => message.content.trim().length > 0)
    .slice(-MAX_AGENT_HISTORY)
    .map((message) => ({ role: message.role, content: message.content }));
}

function isTouchDevice(): boolean {
  return 'ontouchstart' in document.documentElement || navigator.maxTouchPoints > 0;
}

export function ChatPanel({ onClose, onCollapse }: { onClose?: () => void; onCollapse?: () => void }) {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const [messages, setMessages] = useState<ChatMessage[]>(loadMessages);
  const [systemRole, setSystemRole] = useState<string>(loadSystemRole);
  const [temperature, setTemperature] = useState<number>(loadTemperature);
  const [draft, setDraft] = useState('');
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [pending, setPending] = useState('');
  const [pendingAgent, setPendingAgent] = useState<AgentRunRecord | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<ChatError | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [agentMode, setAgentMode] = useState<boolean>(loadAgentMode);

  const chatStatus = useChatStatus();
  // File upload is only offered while the backend reports a usable LLM.
  const llmReady = chatStatus.data?.configured === true;
  const { addArtifact, clear: clearArtifacts } = useAgentWorkspace();

  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const stickRef = useRef(true);
  const pendingRef = useRef('');
  const controllerRef = useRef<AbortController | null>(null);
  const frameRef = useRef<number | null>(null);
  const runIdRef = useRef(0);

  useEffect(() => {
    saveMessages(messages);
  }, [messages]);

  useEffect(() => {
    saveToStorage(STORAGE_KEYS.systemRole, systemRole);
  }, [systemRole]);

  useEffect(() => {
    saveToStorage(STORAGE_KEYS.temperature, String(temperature));
  }, [temperature]);

  useEffect(() => {
    saveToStorage(STORAGE_KEYS.agentMode, String(agentMode));
  }, [agentMode]);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
      if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    },
    [],
  );

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'auto') => {
    const element = scrollRef.current;
    if (!element) return;
    element.scrollTo?.({ top: element.scrollHeight, behavior });
  }, []);

  const handleScroll = () => {
    const element = scrollRef.current;
    if (!element) return;
    const distance = element.scrollHeight - element.scrollTop - element.clientHeight;
    stickRef.current = distance <= STICK_THRESHOLD_PX;
  };

  useEffect(() => {
    if (stickRef.current) scrollToBottom();
  }, [messages, pending, pendingAgent, scrollToBottom]);

  // Deltas arrive token by token; batch them into one render per frame.
  const appendDelta = (delta: string) => {
    pendingRef.current += delta;
    if (frameRef.current === null) {
      frameRef.current = requestAnimationFrame(() => {
        frameRef.current = null;
        setPending(pendingRef.current);
      });
    }
  };

  const run = async (history: ChatMessage[]) => {
    const runId = ++runIdRef.current;
    const controller = new AbortController();
    controllerRef.current = controller;
    pendingRef.current = '';
    setPending('');
    setPendingAgent(null);
    setError(null);
    setStreaming(true);
    stickRef.current = true;

    // A mid-stream error arrives as an event, not as a rejection, so it is
    // kept in a box the finally block can read.
    const outcome: { failure: ChatError | null } = { failure: null };
    const record: AgentRunRecord = { steps: [], tools: [], artifacts: [] };

    try {
      if (agentMode) {
        await runAgent({
          messages: toAgentMessages(history),
          locale,
          signal: controller.signal,
          onEvent: (event) => {
            if ('step' in event) {
              record.steps.push(event.step);
            } else if ('tool' in event) {
              const index = record.tools.findIndex((tool) => tool.ref === event.tool.ref);
              if (index === -1) record.tools.push(event.tool);
              else record.tools[index] = event.tool;
            } else if ('artifact' in event) {
              addArtifact(event.artifact);
              record.artifacts.push({
                id: event.artifact.id,
                kind: event.artifact.type,
                title: event.artifact.title,
                rows:
                  event.artifact.type === 'table'
                    ? event.artifact.rows.length
                    : event.artifact.chart.series.length,
                columns: event.artifact.type === 'table' ? event.artifact.columns.length : 1,
              });
            } else if ('delta' in event) {
              appendDelta(event.delta);
            } else if ('error' in event) {
              outcome.failure = { code: event.error.code, message: event.error.message };
            } else if ('done' in event) {
              record.done = event.done;
            }
            setPendingAgent({
              ...record,
              steps: [...record.steps],
              tools: [...record.tools],
              artifacts: [...record.artifacts],
            });
          },
        });
      } else {
        await streamChat({
          messages: toRequestMessages(history, systemRole, MAX_HISTORY_MESSAGES),
          temperature,
          locale,
          signal: controller.signal,
          onDelta: appendDelta,
        });
      }
    } catch (err) {
      if (!isAbortError(err)) {
        outcome.failure =
          err instanceof ChatStreamError || err instanceof AgentStreamError
            ? { code: err.code, message: err.message }
            : { code: 'UNKNOWN_ERROR', message: '请求失败，请稍后重试。' };
      }
    } finally {
      if (frameRef.current !== null) {
        cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
      }
      const content = pendingRef.current;
      pendingRef.current = '';
      const hasAgentRecord =
        record.steps.length > 0 || record.tools.length > 0 || record.artifacts.length > 0;
      // A cleared conversation drops whatever this run still produced.
      if (runIdRef.current === runId) {
        setPending('');
        setPendingAgent(null);
        if (content || hasAgentRecord) {
          setMessages((prev) => [
            ...prev,
            {
              role: 'assistant',
              content,
              agent: hasAgentRecord ? record : undefined,
            },
          ]);
        }
        setError(outcome.failure);
        setStreaming(false);
        controllerRef.current = null;
        if (!isTouchDevice()) textareaRef.current?.focus();
      }
    }
  };

  const readyAttachments = attachments.filter((attachment) => attachment.status === 'ready');
  const attachmentsBusy = attachments.some((attachment) => attachment.status !== 'ready');
  const canSend =
    !streaming &&
    !attachmentsBusy &&
    (draft.trim().length > 0 || (!agentMode && readyAttachments.length > 0));

  const toggleAgentMode = () => {
    // The agent reads the database, not uploaded files, so staged files go away.
    if (!agentMode) setAttachments([]);
    setAgentMode(!agentMode);
  };

  const send = () => {
    if (!canSend) return;
    const content = draft.trim();
    const next: ChatMessage[] = [
      ...messages,
      {
        role: 'user',
        content,
        attachments: readyAttachments.length > 0 ? readyAttachments : undefined,
      },
    ];
    setMessages(next);
    setDraft('');
    setAttachments([]);
    if (textareaRef.current) textareaRef.current.style.height = 'auto';
    if (fileInputRef.current) fileInputRef.current.value = '';
    void run(next);
  };

  const updateAttachment = (id: string, patch: Partial<Attachment>) => {
    setAttachments((prev) => prev.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  };

  const handleFiles = (fileList: FileList | null) => {
    if (!fileList || !llmReady || agentMode) return;
    const files = Array.from(fileList).slice(0, MAX_ATTACHMENTS - attachments.length);
    for (const file of files) {
      const id = newId();
      setAttachments((prev) => [
        ...prev,
        {
          id,
          name: file.name,
          kind: detectKind(file),
          mimeType: file.type,
          size: file.size,
          status: 'loading',
        },
      ]);
      parseFile(file)
        .then((parsed) => updateAttachment(id, { ...parsed, status: 'ready', error: undefined }))
        .catch((err: unknown) => {
          updateAttachment(id, {
            status: 'error',
            error: err instanceof Error ? err.message : '解析失败',
          });
        });
    }
  };

  const stop = () => {
    controllerRef.current?.abort();
  };

  const retry = () => {
    if (streaming) return;
    const last = messages[messages.length - 1];
    const next = last?.role === 'assistant' ? messages.slice(0, -1) : messages;
    if (next.length === 0) return;
    setMessages(next);
    void run(next);
  };

  const clear = () => {
    runIdRef.current += 1;
    controllerRef.current?.abort();
    controllerRef.current = null;
    pendingRef.current = '';
    setMessages([]);
    setPending('');
    setPendingAgent(null);
    setError(null);
    setDraft('');
    setAttachments([]);
    setStreaming(false);
    // The tables in the panel belong to this conversation, so they go too.
    clearArtifacts();
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.nativeEvent.isComposing || event.shiftKey) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      send();
    }
  };

  const handleInput = (event: React.ChangeEvent<HTMLTextAreaElement>) => {
    setDraft(event.target.value);
    const element = event.target;
    element.style.height = 'auto';
    element.style.height = `${element.scrollHeight}px`;
  };

  const isEmpty = messages.length === 0 && !pending && !pendingAgent && !error;
  const uploadDisabled = !llmReady || agentMode || attachments.length >= MAX_ATTACHMENTS;
  const uploadHint = !llmReady
    ? '请先在 backend/.env 配置 openai_apikey'
    : agentMode
      ? 'Agent 制表模式不支持附件'
      : attachments.length >= MAX_ATTACHMENTS
        ? `最多上传 ${MAX_ATTACHMENTS} 个文件`
        : '上传文件';
  const examplePrompts = agentMode ? AGENT_EXAMPLE_PROMPTS : EXAMPLE_PROMPTS;

  return (
    <div className="flex flex-col h-full min-h-0 bg-panel-white text-slate-ink">
      <div className="h-14 shrink-0 px-4 border-b border-hairline-border flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="w-7 h-7 rounded bg-deep-teal text-on-deep-teal flex items-center justify-center shrink-0">
            <Bot className="w-4 h-4" strokeWidth={1.5} />
          </div>
          <div className="flex flex-col min-w-0">
            <span className="text-[14px] leading-none font-semibold truncate">AI 情报助手</span>
            <span className="text-[12px] leading-[16px] text-slate-muted truncate">
              {streaming
                ? agentMode
                  ? 'Agent 正在取数制表…'
                  : '正在生成…'
                : agentMode
                  ? 'Agent 制表模式：查库并生成表格'
                  : '使用工作台配置的 LLM'}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => setSettingsOpen((prev) => !prev)}
            aria-label="对话设置"
            aria-expanded={settingsOpen}
            className={`w-8 h-8 rounded border flex items-center justify-center transition-colors duration-150 ease-out ${
              settingsOpen
                ? 'border-primary-90 bg-light-primary-container text-deep-teal'
                : 'border-hairline-border text-slate-muted hover:text-slate-ink hover:bg-neutral-95'
            }`}
          >
            <Settings2 className="w-4 h-4" strokeWidth={1.5} />
          </button>
          <button
            type="button"
            onClick={clear}
            disabled={isEmpty && !draft}
            aria-label="清空对话"
            className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 disabled:opacity-40 disabled:pointer-events-none transition-colors duration-150 ease-out"
          >
            <Eraser className="w-4 h-4" strokeWidth={1.5} />
          </button>
          {onClose ? (
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭对话区"
              className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
            >
              <X className="w-4 h-4" strokeWidth={1.5} />
            </button>
          ) : onCollapse ? (
            <button
              type="button"
              onClick={onCollapse}
              aria-label={t('chat.collapseAria')}
              title={t('chat.collapseAria')}
              className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
            >
              <PanelRightClose className="w-4 h-4" strokeWidth={1.5} />
            </button>
          ) : null}
        </div>
      </div>

      {settingsOpen ? (
        <SystemRoleSettings
          systemRole={systemRole}
          onSystemRoleChange={setSystemRole}
          temperature={temperature}
          onTemperatureChange={setTemperature}
        />
      ) : null}

      <div
        ref={scrollRef}
        onScroll={handleScroll}
        role="log"
        aria-live="polite"
        aria-label="对话记录"
        className="flex-1 min-h-0 overflow-y-auto px-4"
      >
        {isEmpty ? (
          <div className="h-full min-h-[240px] flex flex-col items-center justify-center gap-3 text-center">
            <div className="w-10 h-10 rounded-full bg-light-primary-container text-deep-teal flex items-center justify-center">
              <Bot className="w-5 h-5" strokeWidth={1.5} />
            </div>
            <p className="text-[13px] text-slate-muted">
              {agentMode ? '描述要整理的数据，Agent 会查库并出表' : '询问药物、靶点、临床试验或监管动态'}
            </p>
            <div className="flex flex-col gap-1.5 w-full">
              {examplePrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => {
                    setDraft(prompt);
                    textareaRef.current?.focus();
                  }}
                  className="w-full text-left px-3 py-2 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink hover:border-deep-teal transition-colors duration-150 ease-out"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {messages.map((message, index) => (
          <MessageItem
            key={index}
            message={message}
            showRetry={!streaming && message.role === 'assistant' && index === messages.length - 1}
            onRetry={retry}
          />
        ))}
        {pending || pendingAgent ? (
          <MessageItem
            message={{ role: 'assistant', content: pending, agent: pendingAgent ?? undefined }}
            running
          />
        ) : null}
        {error ? <ErrorMessageItem error={error} onRetry={retry} /> : null}
        {streaming && !pending && !pendingAgent ? (
          <div className="py-3 flex items-center gap-2 text-[13px] text-slate-muted">
            <span className="w-7 h-7 rounded-full bg-deep-teal text-on-deep-teal flex items-center justify-center">
              <Bot className="w-3.5 h-3.5" strokeWidth={1.5} />
            </span>
            <span className="animate-pulse">正在思考…</span>
          </div>
        ) : null}
      </div>

      <div className="shrink-0 p-3 border-t border-hairline-border">
        {attachments.length > 0 ? (
          <div className="mb-2 flex flex-wrap gap-1">
            {attachments.map((attachment) => (
              <AttachmentChip
                key={attachment.id}
                attachment={attachment}
                onRemove={() =>
                  setAttachments((prev) => prev.filter((item) => item.id !== attachment.id))
                }
              />
            ))}
          </div>
        ) : null}

        <div className="flex items-end gap-2 rounded border border-hairline-border bg-lab-canvas focus-within:border-deep-teal transition-colors duration-150 ease-out">
          <input
            ref={fileInputRef}
            id="chat-file-upload"
            name="chat-file-upload"
            type="file"
            multiple
            accept={ACCEPTED_FILE_TYPES}
            onChange={(event) => handleFiles(event.target.files)}
            className="hidden"
            aria-label="选择文件"
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploadDisabled}
            title={uploadHint}
            aria-label="上传文件"
            className="m-1 w-8 h-8 shrink-0 rounded flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 disabled:opacity-40 disabled:pointer-events-none"
          >
            <Paperclip className="w-4 h-4" strokeWidth={1.5} />
          </button>
          <button
            type="button"
            onClick={toggleAgentMode}
            aria-pressed={agentMode}
            aria-label="Agent 制表模式"
            title={
              agentMode
                ? 'Agent 制表模式已开启：回答由查库结果生成，表格显示在产出面板'
                : '开启 Agent 制表模式：描述任务，Agent 查库并生成表格'
            }
            className={`m-1 w-8 h-8 shrink-0 rounded flex items-center justify-center transition-colors duration-150 ease-out ${
              agentMode
                ? 'bg-light-primary-container text-deep-teal border border-primary-90'
                : 'text-slate-muted hover:text-slate-ink hover:bg-neutral-95'
            }`}
          >
            <Table2 className="w-4 h-4" strokeWidth={1.5} />
          </button>
          <textarea
            ref={textareaRef}
            id="chat-message-input"
            name="chat-message-input"
            value={draft}
            onChange={handleInput}
            onKeyDown={handleKeyDown}
            rows={1}
            placeholder={agentMode ? '描述要整理的数据…' : '输入问题…'}
            aria-label="输入问题"
            className="flex-1 min-w-0 min-h-[40px] max-h-36 resize-none bg-transparent px-3 py-2 text-[13px] leading-[20px] outline-none placeholder:text-slate-muted"
          />
          {streaming ? (
            <button
              type="button"
              onClick={stop}
              aria-label="停止生成"
              className="m-1 w-8 h-8 shrink-0 rounded bg-slate-ink text-panel-white flex items-center justify-center hover:opacity-90"
            >
              <Square className="w-3.5 h-3.5" strokeWidth={2} />
            </button>
          ) : (
            <button
              type="button"
              onClick={send}
              disabled={!canSend}
              aria-label="发送"
              className="m-1 w-8 h-8 shrink-0 rounded bg-deep-teal text-on-deep-teal flex items-center justify-center hover:opacity-90 disabled:opacity-40 disabled:pointer-events-none"
            >
              <Send className="w-3.5 h-3.5" strokeWidth={1.5} />
            </button>
          )}
        </div>
        <p className="mt-1.5 text-[11px] text-slate-muted">
          {!llmReady
            ? 'LLM 未配置：配置 openai_apikey 后可对话和上传文件'
            : agentMode
              ? 'Enter 发送 · Shift + Enter 换行 · 生成的表在产出面板'
              : 'Enter 发送 · Shift + Enter 换行'}
        </p>
      </div>
    </div>
  );
}
