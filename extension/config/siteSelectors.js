// siteSelectors.js — where sites put the text worth reading.
//
// AI chat sites: when nothing is selected, Read Me, Kokoro reads the LAST
// matching element (the newest reply) instead of the whole page.
// Q&A sites (Stack Exchange): it reads the title, the question and every
// answer in order, and skips votes, comments, sidebars and menus.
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

  // Q&A sites: the parts to read, in order. Each answer gets a short spoken
  // label ("Answer 2.") so you can hear where one ends and the next begins.
  const QA_SITES = [
    {
      name: 'Stack Exchange',
      // Stack Overflow, Ask Ubuntu, Super User, Server Fault, MathOverflow
      // and every *.stackexchange.com site share the same HTML.
      host: /(^|\.)(stackoverflow\.com|stackexchange\.com|askubuntu\.com|superuser\.com|serverfault\.com|mathoverflow\.net|stackapps\.com)$/,
      title: '#question-header h1',
      question: '#question .js-post-body',
      answers: '#answers .answer',
      answerBody: '.js-post-body',
      acceptedClass: 'accepted-answer',
      area: '#question-header, #question, #answers', // where Alt+click means "this Q&A"
    },
  ];

  const qaSite = (hostname) => QA_SITES.find((s) => s.host.test(hostname));

  // [{ el, label }] for a question page, or null (not a Q&A site, or a page
  // without a question such as the home page or a tag list).
  function findQaParts(doc, hostname) {
    const site = qaSite(hostname);
    const question = site && doc.querySelector(site.question);
    if (!question) return null;
    const parts = [];
    const title = doc.querySelector(site.title);
    if (title) parts.push({ el: title, label: '' });
    parts.push({ el: question, label: '' });
    [...doc.querySelectorAll(site.answers)].forEach((answer, i) => {
      const body = answer.querySelector(site.answerBody);
      if (!body) return;
      const accepted = answer.classList.contains(site.acceptedClass);
      parts.push({ el: body, label: `Answer ${i + 1}${accepted ? ', accepted' : ''}.` });
    });
    return parts;
  }

  // Is `node` inside a Q&A page's question or answers (for "read from here")?
  function isQaArea(node, hostname) {
    const site = qaSite(hostname);
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    return !!(site && el && el.closest(site.area));
  }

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

  const api = { SITES, QA_SITES, findLastAiReply, findAiReplyContaining, findQaParts, isQaArea };
  root.KokoroSites = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(globalThis);
