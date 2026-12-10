/// <reference types="vite/client" />

declare module 'markdown-it-katex';
declare module 'markdown-it-highlightjs';
declare module 'mammoth';

// Minimal typings for the Node built-ins used by tests; the app itself is browser-only.
declare module 'node:fs' {
  export function readFileSync(path: string): Uint8Array<ArrayBuffer>;
}
