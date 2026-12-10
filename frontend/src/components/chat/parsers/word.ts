// Word (.docx) text extraction. Loaded on demand; legacy .doc is not supported.
import mammoth from 'mammoth';

export async function extractWordText(buffer: ArrayBuffer): Promise<string> {
  // Mammoth's browser build reads `arrayBuffer`, its Node build reads `buffer`.
  // Passing both keeps the parser usable under Vitest as well as in the browser.
  const result = await mammoth.extractRawText({
    arrayBuffer: buffer,
    buffer: new Uint8Array(buffer),
  });
  return result.value;
}
