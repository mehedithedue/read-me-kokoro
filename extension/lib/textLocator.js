// textLocator.js — find where each spoken chunk sits in the page's words.
//
// The chunks were cleaned (URLs → "link", code → "Code block skipped",
// headings got a full stop…), so they don't match the page text exactly.
// Instead of matching characters, we match WORDS:
//   1. find any 3 words in a row from the chunk in the page, searching from
//      where the last chunk ended (so repeated phrases resolve in order);
//      if none match, try 2-word pairs, but only nearby;
//   2. snap back to the chunk's first word, and find its last words.
// A chunk that can't be found gets `null` and simply isn't highlighted.
//
// Pure logic (no DOM) so it can be unit-tested in Node.

(function (root) {
  'use strict';

  const WORD = /[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu;
  const PROBE = 3;          // how many words must match in a row
  const SEARCH_AHEAD = 4000; // words to scan past the cursor (skipped code can be long)

  function tokenize(text) {
    return (text.match(WORD) || []).map((w) => w.toLowerCase().replace(/’/g, "'"));
  }

  // Index of the first position >= from where `seq` appears in `words`.
  function findSeq(words, seq, from, to) {
    const last = Math.min(to, words.length - seq.length);
    outer: for (let i = Math.max(0, from); i <= last; i++) {
      for (let k = 0; k < seq.length; k++) if (words[i + k] !== seq[k]) continue outer;
      return i;
    }
    return -1;
  }

  // pageWords: lower-cased words of the page, in order.
  // Returns one { start, end } (inclusive word indexes) or null per chunk.
  function locateChunks(pageWords, chunks) {
    let cursor = 0;
    return chunks.map((chunk) => {
      const found = locateOne(pageWords, tokenize(chunk), cursor);
      if (found) cursor = found.end + 1;
      return found;
    });
  }

  function locateOne(pw, cw, cursor) {
    if (!cw.length) return null;
    // Try 3-word windows from anywhere in the chunk, then 2-word windows.
    // 2-word pairs ("of the") are common, so they may only match nearby.
    for (const n of [PROBE, 2, 1]) {
      if (n > cw.length) continue;
      if (n === 1 && cw.length > 2) continue; // single words only for tiny chunks
      const reach = n === PROBE ? SEARCH_AHEAD : cw.length + 60;
      for (let off = 0; off <= cw.length - n; off++) {
        const at = findSeq(pw, cw.slice(off, off + n), cursor, cursor + reach);
        if (at < 0) continue;

        // Snap back to the chunk's real first word if it's just before;
        // if it isn't there (e.g. "code block skipped"), start at the match.
        let start = at;
        for (let j = at; j >= Math.max(cursor, at - off - 10); j--) {
          if (pw[j] === cw[0]) { start = j; break; }
        }

        // End: the chunk's last words shortly after; otherwise estimate.
        const span = cw.length;
        let end = -1;
        for (const m of [Math.min(PROBE, span), 2, 1]) {
          if (m > span) continue;
          const e = findSeq(pw, cw.slice(-m), at, start + span + 40);
          if (e >= 0) { end = e + m - 1; break; }
        }
        if (end < start) end = Math.min(pw.length - 1, start + span - 1);
        return { start, end };
      }
    }
    return null;
  }

  const api = { tokenize, locateChunks, WORD };
  root.KokoroText = Object.assign(root.KokoroText || {}, api);
  if (typeof module === 'object' && module.exports) module.exports = api;
})(globalThis);
