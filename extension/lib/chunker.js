// chunker.js — split clean text into sentence-sized chunks for streaming TTS.
//
// Why chunks: each chunk is one server request. About one sentence per
// chunk means the first audio starts fast, and the page highlight and
// prev/next move sentence by sentence. Very short sentences ("Hello!") are
// merged with the next one; very long ones are split at commas, then
// spaces (max 250 characters). A chunk never breaks inside a word.
//
// Plain script for the same reason as textCleaner.js.

(function (root) {
  'use strict';

  const MIN_CHARS = 40;
  const MAX_CHARS = 250;
  // Put between parts that must never share a chunk (e.g. two Q&A answers):
  // a short last sentence is then not glued to the next part's first one.
  const SECTION_BREAK = '\f';

  // Intl.Segmenter splits after these, but they don't end a sentence.
  const ABBREVIATION = /(?:^|[\s(])(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|Mt|vs|etc|Inc|Ltd|Co|No|Fig|approx|e\.g|i\.e|a\.m|p\.m|U\.S)\.$/i;
  const INITIAL = /(?:^|\s)[A-Z]\.$/; // "J. R. R. Tolkien"

  const segmenter = new Intl.Segmenter('en', { granularity: 'sentence' });

  function splitSentences(text) {
    const out = [];
    for (const paragraph of text.split(/\n+/)) {
      let p = paragraph.trim();
      if (!p) continue;
      // A heading or list item without punctuation would run into the next
      // sentence with no pause, so give it a full stop.
      if (!/[.!?:;…]["')\]]*$/.test(p)) p += '.';

      let pending = '';
      for (const { segment } of segmenter.segment(p)) {
        const s = segment.trim();
        if (!s) continue;
        pending = pending ? `${pending} ${s}` : s;
        if (!ABBREVIATION.test(pending) && !INITIAL.test(pending)) {
          out.push(pending);
          pending = '';
        }
      }
      if (pending) out.push(pending);
    }
    return out;
  }

  // Break one over-long sentence at clause marks, then at spaces.
  function splitLong(sentence, max) {
    const pieces = [];
    let cur = '';
    const parts = sentence.split(/(?<=[,;:—–])\s+|\s+/);
    for (const part of parts) {
      if (part.length > max) {
        // A single "word" longer than max (e.g. a hash): hard-cut it.
        if (cur) { pieces.push(cur); cur = ''; }
        for (let i = 0; i < part.length; i += max) pieces.push(part.slice(i, i + max));
        continue;
      }
      if (!cur) cur = part;
      else if (cur.length + 1 + part.length <= max) cur += ` ${part}`;
      else { pieces.push(cur); cur = part; }
    }
    if (cur) pieces.push(cur);
    return pieces;
  }

  function chunkText(text, { min = MIN_CHARS, max = MAX_CHARS } = {}) {
    if (typeof text !== 'string' || !text.trim()) return [];
    if (text.includes(SECTION_BREAK)) {
      return text.split(SECTION_BREAK).flatMap((part) => chunkText(part, { min, max }));
    }
    const chunks = [];
    let cur = '';
    const flush = () => { if (cur) { chunks.push(cur); cur = ''; } };

    for (const sentence of splitSentences(text)) {
      if (sentence.length > max) {
        flush();
        chunks.push(...splitLong(sentence, max));
      } else if (!cur) {
        cur = sentence;
      } else if (cur.length < min && cur.length + 1 + sentence.length <= max) {
        cur += ` ${sentence}`; // too short alone: merge with the next
      } else {
        flush();
        cur = sentence;
      }
    }
    flush();
    return chunks;
  }

  const api = { chunkText, splitSentences, MIN_CHARS, MAX_CHARS, SECTION_BREAK };
  root.KokoroText = Object.assign(root.KokoroText || {}, api);
  if (typeof module === 'object' && module.exports) module.exports = api;
})(globalThis);
