// Excel (.xlsx / .xlsm) text extraction. Loaded on demand; each sheet becomes a
// tab-separated block so the model can read the tables.
import readXlsxFile from 'read-excel-file/browser';
import type { CellValue, Sheet } from 'read-excel-file/browser';

export interface ExtractedWorkbook {
  text: string;
  sheets: number;
  rows: number;
}

function cellToString(value: CellValue | null | undefined): string {
  if (value === null || value === undefined) return '';
  if (value instanceof Date) return value.toISOString();
  return String(value);
}

export async function extractExcelText(buffer: ArrayBuffer): Promise<ExtractedWorkbook> {
  const sheets: Sheet[] = await readXlsxFile(buffer);
  let rows = 0;
  const sections = sheets.map((sheet) => {
    rows += sheet.data.length;
    const body = sheet.data.map((row) => row.map(cellToString).join('\t')).join('\n');
    return `## 工作表：${sheet.sheet}\n${body}`;
  });
  return { text: sections.join('\n\n'), sheets: sheets.length, rows };
}
