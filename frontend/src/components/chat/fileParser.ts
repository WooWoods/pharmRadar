// Turns an uploaded file into something the model can read: extracted text for
// text and document files, a base64 data URL for images. PDF, Word and Excel
// parsers are loaded on demand because their libraries are large.
import type { AttachmentKind } from './types';

export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_EXTRACTED_CHARS = 60_000;
export const MAX_IMAGE_DIMENSION = 2048;
/** Data URLs below this size are sent as-is; larger images are downscaled. */
const DOWNSIZE_THRESHOLD_CHARS = 1_500_000;

const TEXT_EXTENSIONS = new Set([
  'txt', 'md', 'markdown', 'csv', 'tsv', 'json', 'jsonl', 'xml', 'yaml', 'yml', 'html', 'htm',
  'log', 'py', 'js', 'jsx', 'ts', 'tsx', 'java', 'c', 'cpp', 'h', 'go', 'rs', 'sql', 'r', 'sh',
  'ini', 'toml', 'tex',
]);
const WORD_EXTENSIONS = new Set(['docx']);
const EXCEL_EXTENSIONS = new Set(['xlsx', 'xlsm']);
const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'webp', 'gif']);
const IMAGE_MIME_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp', 'image/gif']);

export const ACCEPTED_FILE_TYPES = [
  ...[...TEXT_EXTENSIONS, ...WORD_EXTENSIONS, ...EXCEL_EXTENSIONS, ...IMAGE_EXTENSIONS],
].map((extension) => `.${extension}`).join(',');

export interface ParsedFile {
  kind: AttachmentKind;
  text?: string;
  dataUrl?: string;
  summary?: string;
}

function extensionOf(name: string): string {
  const index = name.lastIndexOf('.');
  return index === -1 ? '' : name.slice(index + 1).toLowerCase();
}

/** Classify a file by extension, falling back to its MIME type. */
export function detectKind(file: File): AttachmentKind {
  const extension = extensionOf(file.name);
  if (extension === 'pdf') return 'pdf';
  if (WORD_EXTENSIONS.has(extension)) return 'word';
  if (EXCEL_EXTENSIONS.has(extension)) return 'excel';
  if (IMAGE_EXTENSIONS.has(extension) && IMAGE_MIME_TYPES.has(file.type)) return 'image';
  if (TEXT_EXTENSIONS.has(extension) || file.type.startsWith('text/')) return 'text';
  return 'unknown';
}

export function formatCharCount(count: number): string {
  return `${count.toLocaleString('en-US')} 字`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function truncate(text: string): { text: string; truncated: boolean } {
  if (text.length <= MAX_EXTRACTED_CHARS) return { text, truncated: false };
  return { text: text.slice(0, MAX_EXTRACTED_CHARS), truncated: true };
}

function readAsText(file: File): Promise<string> {
  if (typeof file.text === 'function') return file.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsText(file);
  });
}

function readAsArrayBuffer(file: File): Promise<ArrayBuffer> {
  if (typeof file.arrayBuffer === 'function') return file.arrayBuffer();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsArrayBuffer(file);
  });
}

/** Wrap a parser failure in a message that is safe to show in the chat. */
async function withParserErrors<T>(parse: () => Promise<T>): Promise<T> {
  try {
    return await parse();
  } catch (err) {
    const name = err instanceof Error ? err.name : '';
    if (name === 'PasswordException') throw new Error('PDF 受密码保护');
    if (name === 'InvalidPDFException' || name === 'FormatError') {
      throw new Error('无法解析该文件，文件可能已损坏');
    }
    throw new Error('无法解析该文件，文件可能已损坏或格式不受支持');
  }
}

function finalize(text: string, prefix: string): { text: string; summary: string } {
  const normalized = text.replace(/\r\n?/g, '\n').replace(/[ \t]+\n/g, '\n').trim();
  if (!normalized) throw new Error('未提取到文字');
  const { text: truncated, truncated: wasTruncated } = truncate(normalized);
  const summary = [prefix, formatCharCount(truncated.length) + (wasTruncated ? '（已截断）' : '')]
    .filter(Boolean)
    .join(' · ');
  return { text: truncated, summary };
}

async function parsePdf(file: File): Promise<ParsedFile> {
  const buffer = await readAsArrayBuffer(file);
  const { extractPdfText } = await import('./parsers/pdf');
  const pdf = await withParserErrors(() => extractPdfText(buffer));
  if (!pdf.text.trim()) throw new Error('未提取到文字，可能是扫描件');
  const { text, summary } = finalize(pdf.text, `${pdf.pages} 页${pdf.truncatedPages ? '（仅前 100 页）' : ''}`);
  return { kind: 'pdf', text, summary };
}

async function parseWord(file: File): Promise<ParsedFile> {
  const buffer = await readAsArrayBuffer(file);
  const { extractWordText } = await import('./parsers/word');
  const raw = await withParserErrors(() => extractWordText(buffer));
  const { text, summary } = finalize(raw, 'Word');
  return { kind: 'word', text, summary };
}

async function parseExcel(file: File): Promise<ParsedFile> {
  const buffer = await readAsArrayBuffer(file);
  const { extractExcelText } = await import('./parsers/excel');
  const workbook = await withParserErrors(() => extractExcelText(buffer));
  const { text, summary } = finalize(workbook.text, `${workbook.sheets} 个工作表 · ${workbook.rows} 行`);
  return { kind: 'excel', text, summary };
}

async function parseText(file: File): Promise<ParsedFile> {
  const raw = await readAsText(file);
  if (raw.includes('\u0000')) {
    throw new Error('不是文本文件');
  }
  const { text, summary } = finalize(raw, '');
  return { kind: 'text', text, summary };
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

function loadImage(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('无法解码图片'));
    image.src = dataUrl;
  });
}

/**
 * Shrink large images so a photo does not turn into a multi-megabyte request.
 * Small images are returned untouched, without decoding them at all.
 */
async function downscale(dataUrl: string, mimeType: string): Promise<{ dataUrl: string; summary: string }> {
  const image = await loadImage(dataUrl);
  const { naturalWidth: width, naturalHeight: height } = image;
  const longest = Math.max(width, height);
  const scale = longest > MAX_IMAGE_DIMENSION ? MAX_IMAGE_DIMENSION / longest : 1;
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext('2d');
  if (!context) throw new Error('浏览器不支持图片缩放');
  context.drawImage(image, 0, 0, canvas.width, canvas.height);

  const outputType = mimeType === 'image/png' || mimeType === 'image/webp' ? mimeType : 'image/jpeg';
  const resized = canvas.toDataURL(outputType, 0.85);
  return { dataUrl: resized, summary: `${canvas.width}×${canvas.height}` };
}

async function parseImage(file: File): Promise<ParsedFile> {
  const raw = await readAsDataUrl(file);
  if (raw.length <= DOWNSIZE_THRESHOLD_CHARS) {
    return { kind: 'image', dataUrl: raw, summary: formatBytes(file.size) };
  }
  const { dataUrl, summary } = await downscale(raw, file.type);
  return { kind: 'image', dataUrl, summary };
}

/**
 * Extract the readable content of a file. Rejects with a user-facing message
 * when the file is unsupported, empty, too large, or cannot be parsed.
 */
export async function parseFile(file: File): Promise<ParsedFile> {
  const kind = detectKind(file);
  if (kind === 'unknown') throw new Error('不支持的文件类型');
  if (file.size === 0) throw new Error('文件为空');
  if (file.size > MAX_FILE_BYTES) throw new Error('文件超过 10 MB');

  switch (kind) {
    case 'text':
      return parseText(file);
    case 'image':
      return parseImage(file);
    case 'pdf':
      return parsePdf(file);
    case 'word':
      return parseWord(file);
    case 'excel':
      return parseExcel(file);
    default:
      throw new Error('不支持的文件类型');
  }
}
