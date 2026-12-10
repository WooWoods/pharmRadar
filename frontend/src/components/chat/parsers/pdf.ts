// PDF text extraction. Loaded on demand: pdf.js and its worker are large.
import { GlobalWorkerOptions, getDocument } from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

GlobalWorkerOptions.workerSrc = workerUrl;

/** Reading more pages than this is rarely useful for a chat attachment. */
export const MAX_PDF_PAGES = 100;

export interface ExtractedPdf {
  text: string;
  pages: number;
  truncatedPages: boolean;
}

export async function extractPdfText(buffer: ArrayBuffer): Promise<ExtractedPdf> {
  const task = getDocument({ data: new Uint8Array(buffer) });
  try {
    const document = await task.promise;
    const pageCount = Math.min(document.numPages, MAX_PDF_PAGES);
    const pages: string[] = [];
    for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
      const page = await document.getPage(pageNumber);
      const content = await page.getTextContent();
      const lines: string[] = [];
      let line = '';
      for (const item of content.items) {
        if (!('str' in item)) continue;
        line += item.str;
        if (item.hasEOL) {
          lines.push(line);
          line = '';
        }
      }
      if (line) lines.push(line);
      pages.push(lines.join('\n'));
    }
    return {
      text: pages.join('\n\n'),
      pages: document.numPages,
      truncatedPages: document.numPages > pageCount,
    };
  } finally {
    // Releases the document and tears down the worker started for this file.
    await task.destroy();
  }
}
