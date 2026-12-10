import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { detectKind, parseFile } from '../components/chat/fileParser';

function fixture(name: string): File {
  const bytes = readFileSync(`src/test/fixtures/${name}`);
  return new File([bytes as BlobPart], name);
}

describe('detectKind', () => {
  it('classifies by extension, with the MIME type as fallback', () => {
    const docx = new File([''], 'report.docx', { type: 'application/octet-stream' });
    expect(detectKind(docx)).toBe('word');

    const png = new File([''], 'chart.png', { type: 'image/png' });
    expect(detectKind(png)).toBe('image');

    // A .png name with a non-image MIME type is not treated as an image.
    const fake = new File([''], 'chart.png', { type: 'application/octet-stream' });
    expect(detectKind(fake)).toBe('unknown');

    const csv = new File([''], 'data.csv', { type: 'text/csv' });
    expect(detectKind(csv)).toBe('text');

    const archive = new File([''], 'bundle.zip', { type: 'application/zip' });
    expect(detectKind(archive)).toBe('unknown');
  });
});

describe('parseFile', () => {
  it('extracts text from a Word document', async () => {
    const parsed = await parseFile(fixture('notes.docx'));

    expect(parsed.kind).toBe('word');
    expect(parsed.text).toContain('EGFR 耐药机制');
    expect(parsed.text).toContain('T790M');
    expect(parsed.summary).toMatch(/^Word · [\d,]+ 字$/);
  });

  it('extracts every sheet of a workbook as tab-separated rows', async () => {
    const parsed = await parseFile(fixture('pipeline.xlsx'));

    expect(parsed.kind).toBe('excel');
    expect(parsed.text).toContain('## 工作表：管线');
    expect(parsed.text).toContain('奥希替尼\tEGFR\t已获批');
    expect(parsed.text).toContain('## 工作表：靶点');
    expect(parsed.text).toContain('EGFR\t12');
    expect(parsed.summary).toMatch(/^2 个工作表 · 5 行 · [\d,]+ 字$/);
  });

  it('reports a damaged document instead of throwing the parser error', async () => {
    const broken = new File(['not really a docx'], 'broken.docx');

    await expect(parseFile(broken)).rejects.toThrow('无法解析该文件');
  });

  it('rejects empty and oversized files', async () => {
    await expect(parseFile(new File([], 'empty.txt'))).rejects.toThrow('文件为空');
    const huge = { size: 11 * 1024 * 1024, name: 'huge.txt', type: 'text/plain' } as File;
    await expect(parseFile(huge)).rejects.toThrow('文件超过 10 MB');
  });
});
