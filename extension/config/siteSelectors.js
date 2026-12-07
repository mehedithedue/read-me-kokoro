// siteSelectors.js — where AI chat sites put the assistant's replies.
//
// When nothing is selected on one of these sites, Read Me, Kokoro reads the
// LAST matching element (the newest reply) instead of the whole page.
//
// Chat sites change their HTML often. If a selector stops matching, reading
// simply falls back to the whole page — nothing breaks. To fix one: open the
// site, right-click a reply → Inspect, find a stable attribute, and update it
// here. Selectors are tried in order; the first that matches anything wins.

(function (root) {
  'use strict';

  const SITES = [
    {
      name: 'ChatGPT',
      host: /(^|\.)(chatgpt\.com|chat\.openai\.com)$/,
      selectors: ['[data-message-author-role="assistant"]'],
    },
    {
      name: 'Claude',
      host: /(^|\.)claude\.ai$/,
      selectors: ['.font-claude-response', '.font-claude-message', '[data-testid="assistant-message"]'],
    },
    {
      name: 'Gemini',
      host: /(^|\.)gemini\.google\.com$/,
      selectors: ['model-response message-content', 'model-response'],
    },
    {
      name: 'DeepSeek',
      host: /(^|\.)chat\.deepseek\.com$/,
      selectors: ['.ds-markdown'],
    },
    {
      name: 'Perplexity',
      host: /(^|\.)perplexity\.ai$/,
      selectors: ['[id^="markdown-content"]', '.prose'],
    },
  ];

  // Returns the newest assistant reply element on this page, or null.
  function findLastAiReply(doc, hostname) {
    const site = SITES.find((s) => s.host.test(hostname));
    if (!site) return null;
    for (const selector of site.selectors) {
      const all = doc.querySelectorAll(selector);
      if (all.length) return all[all.length - 1];
    }
    return null;
  }

  // The AI reply that contains `node` (for "read from here"), or null.
  function findAiReplyContaining(node, hostname) {
    const site = SITES.find((s) => s.host.test(hostname));
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    if (!site || !el) return null;
    for (const selector of site.selectors) {
      const reply = el.closest(selector);
      if (reply) return reply;
    }
    return null;
  }

  const api = { SITES, findLastAiReply, findAiReplyContaining };
  root.KokoroSites = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(globalThis);
