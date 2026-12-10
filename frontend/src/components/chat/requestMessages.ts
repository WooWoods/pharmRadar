// Builds the message list sent to the backend. Attachments become a labelled
// text block (extracted document text) and, for images, OpenAI-style
// `image_url` parts. Only the most recent images are sent so a long
// conversation does not keep re-sending every picture.
import type { Attachment, AttachmentKind, ChatMessage, ChatRole } from './types';

export type RequestPart =
  | { type: 'text'; text: string }
  | { type: 'image_url'; image_url: { url: string } };

export interface RequestMessage {
  role: ChatRole;
  content: string | RequestPart[];
}

export const MAX_IMAGES_PER_REQUEST = 4;
const DEFAULT_ATTACHMENT_PROMPT = '请阅读并总结以上附件内容。';

const KIND_LABELS: Record<AttachmentKind, string> = {
  text: '文本',
  pdf: 'PDF',
  word: 'Word',
  excel: 'Excel',
  image: '图片',
  unknown: '文件',
};

function describe(attachment: Attachment): string {
  const label = KIND_LABELS[attachment.kind];
  return attachment.summary ? `${label}，${attachment.summary}` : label;
}

function attachmentBlock(attachment: Attachment, index: number, imageIncluded: boolean): string {
  const header = `【附件 ${index}：${attachment.name}（${describe(attachment)}）】`;
  if (attachment.kind !== 'image') {
    return `${header}\n${attachment.text ?? '（未能提取文本）'}\n【附件 ${index} 结束】`;
  }
  return imageIncluded ? `${header}\n图片内容见下方图片。` : `${header}\n（图片未随本次请求发送）`;
}

export function toRequestMessages(
  messages: ChatMessage[],
  systemRole: string,
  maxHistory: number,
): RequestMessage[] {
  const history = messages.slice(-maxHistory);

  const imageIncluded = new Map<string, boolean>();
  let imageBudget = MAX_IMAGES_PER_REQUEST;
  for (let i = history.length - 1; i >= 0; i -= 1) {
    for (const attachment of history[i].attachments ?? []) {
      if (attachment.kind !== 'image') continue;
      const include = Boolean(attachment.dataUrl) && imageBudget > 0;
      if (include) imageBudget -= 1;
      imageIncluded.set(attachment.id, include);
    }
  }

  const result: RequestMessage[] = [];
  if (systemRole.trim()) result.push({ role: 'system', content: systemRole.trim() });

  for (const message of history) {
    const attachments = message.attachments ?? [];
    if (attachments.length === 0) {
      result.push({ role: message.role, content: message.content });
      continue;
    }

    const sections = attachments.map((attachment, index) =>
      attachmentBlock(attachment, index + 1, imageIncluded.get(attachment.id) === true),
    );
    if (message.content) {
      sections.push(message.content);
    } else if (message.role === 'user') {
      sections.push(DEFAULT_ATTACHMENT_PROMPT);
    }

    const parts: RequestPart[] = [{ type: 'text', text: sections.join('\n\n') }];
    for (const attachment of attachments) {
      if (imageIncluded.get(attachment.id) && attachment.dataUrl) {
        parts.push({ type: 'image_url', image_url: { url: attachment.dataUrl } });
      }
    }
    // A single text part travels as a plain string, like an ordinary message.
    const [firstPart, ...otherParts] = parts;
    result.push({
      role: message.role,
      content: firstPart.type === 'text' && otherParts.length === 0 ? firstPart.text : parts,
    });
  }

  return result;
}
