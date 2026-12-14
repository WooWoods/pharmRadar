/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_GA_MEASUREMENT_ID?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

declare module 'markdown-it-katex';
declare module 'markdown-it-highlightjs';
declare module 'mammoth';

// Minimal typings for the Node built-ins used by tests; the app itself is browser-only.
declare module 'node:fs' {
  export function readFileSync(path: string): Uint8Array<ArrayBuffer>;
}
