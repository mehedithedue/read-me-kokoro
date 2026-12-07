// textCleaner.js — turn page / markdown text into something pleasant to hear.
//
// Plain script (not an ES module) on purpose: Chrome content scripts can't
// `import`, so this file is listed in manifest.json and exposes itself on
// globalThis.KokoroText. Node tests load it with require().

(function (root) {
  'use strict';

  const CODE_BLOCK_SPOKEN = 'Code block skipped.';

  function cleanText(input) {
    if (typeof input !== 'string') return '';
    let t = input.replace(/\r\n?/g, '\n');

    // Fenced code blocks are noise when read aloud.
    // Spaces (not newlines) around it: fences usually sit on their own lines
    // already, and whitespace is normalized at the end.
    t = t.replace(/```[\s\S]*?```|~~~[\s\S]*?~~~/g, ` ${CODE_BLOCK_SPOKEN} `);

    // Images → alt text, links → link text: [text](url) → text
    t = t.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1');
    t = t.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1');

    // Citation and footnote markers: "[1]", "[2, 3]", "[4–6]", Wikipedia's
    // "[citation needed]" / "[edit]". Read aloud they're just noise.
    t = t.replace(/\s?\[(?:\d+(?:\s*[,–-]\s*\d+)*|citation needed|edit|note \d+|[a-z])\]/gi, '');

    // Bare URLs are unreadable ("h t t p s colon slash slash…") → "link".
    t = t.replace(/\b(?:https?:\/\/|www\.)[^\s<>()]+/gi, 'link');

    // Inline code: keep the words, drop the backticks.
    t = t.replace(/`([^`\n]*)`/g, '$1');

    // Line-start markdown: headings, quotes, bullets, numbered-list dots stay.
    t = t.replace(/^[ \t]*#{1,6}[ \t]+/gm, '');
    t = t.replace(/^[ \t]*>[ \t]?/gm, '');
    t = t.replace(/^[ \t]*[-*+•][ \t]+/gm, '');

    // Tables: drop |---|---| rows, read cells as a comma list.
    t = t.replace(/^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*(\n|$)/gm, '');
    t = t.replace(/^[ \t]*\|(.*)\|[ \t]*$/gm, (_, row) =>
      row.split('|').map((c) => c.trim()).filter(Boolean).join(', ') + '.');

    // Horizontal rules (---, ***, ___) before emphasis, so they aren't
    // mistaken for bold/italic markers.
    t = t.replace(/^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$/gm, '');

    // Emphasis markers: **bold**, __bold__, *italic*, _italic_, ~~strike~~
    t = t.replace(/(\*\*|__)(?=\S)([\s\S]*?\S)\1/g, '$2');
    t = t.replace(/(^|[^\w*])\*(?=\S)([^*\n]*?\S)\*(?!\w)/g, '$1$2');
    t = t.replace(/(^|[^\w_])_(?=\S)([^_\n]*?\S)_(?!\w)/g, '$1$2');
    t = t.replace(/~~(.+?)~~/g, '$1');

    // Symbols AI answers love. Emojis (with skin tones, ZWJ families and
    // keycaps) are decoration, not words: drop them. Arrows between words
    // mean "to"; a lone "&" means "and" ("R&D" stays as it is).
    t = t.replace(/\p{Extended_Pictographic}(?:[\u{1F3FB}-\u{1F3FF}️⃣]|‍\p{Extended_Pictographic})*/gu, '');
    t = t.replace(/[️⃣]/g, '');
    t = t.replace(/[ \t]+(?:→|⇒|⟶|->|=>)[ \t]+/g, ' to ');
    t = t.replace(/[ \t]+&[ \t]+/g, ' and ');
    t = t.replace(/^[ \t]*[▪▫◦‣∙·✓✗☐☑☒][ \t]*/gm, '');

    // Whitespace: collapse runs, keep paragraph breaks (the chunker uses them).
    t = t.replace(/[ \t ]+/g, ' ');
    t = t.replace(/ +([.,!?;:…])/g, '$1'); // "great 👍." → "great."
    t = t.replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n');
    return t.trim();
  }

  const api = { cleanText, CODE_BLOCK_SPOKEN };
  root.KokoroText = Object.assign(root.KokoroText || {}, api);
  if (typeof module === 'object' && module.exports) module.exports = api;
})(globalThis);
