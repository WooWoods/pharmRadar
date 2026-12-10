// Markdown rendering for chat messages. Same pipeline as the reference chat UI
// (markdown-it + KaTeX + highlight.js) with raw HTML disabled so model output
// cannot inject markup into the page.
import MarkdownIt from 'markdown-it';
import mdHighlight from 'markdown-it-highlightjs';
import mdKatex from 'markdown-it-katex';
import type { RenderRule } from 'markdown-it/lib/renderer.mjs';

const md = MarkdownIt({
  linkify: true,
  breaks: true,
  html: false,
})
  .use(mdKatex)
  .use(mdHighlight);

const fallbackRule: RenderRule = (tokens, idx, options, _env, self) =>
  self.renderToken(tokens, idx, options);

// Open external links in a new tab without leaking the opener.
const defaultLinkOpen = md.renderer.rules.link_open ?? fallbackRule;
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank');
  tokens[idx].attrSet('rel', 'noopener noreferrer');
  return defaultLinkOpen(tokens, idx, options, env, self);
};

// Fenced code blocks get a copy button; the code itself is kept in a data
// attribute so the click handler never has to parse the rendered HTML.
const defaultFence = md.renderer.rules.fence ?? fallbackRule;
md.renderer.rules.fence = (tokens, idx, options, env, self) => {
  const rawCode = defaultFence(tokens, idx, options, env, self);
  const code = encodeURIComponent(tokens[idx].content);
  return `<div class="chat-code"><button type="button" class="chat-code-copy" data-copy-code="${code}" aria-label="复制代码"></button>${rawCode}</div>`;
};

export function renderMarkdown(source: string): string {
  return md.render(source);
}
