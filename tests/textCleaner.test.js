const { test } = require('node:test');
const assert = require('node:assert/strict');
const { cleanText } = require('../extension/lib/textCleaner.js');

test('replaces fenced code blocks', () => {
  const out = cleanText('Before.\n```js\nconst x = 1;\n```\nAfter.');
  assert.equal(out, 'Before.\nCode block skipped.\nAfter.');
});

test('turns URLs into "link" and keeps markdown link text', () => {
  assert.equal(cleanText('See https://example.com/a?b=1 now.'), 'See link now.');
  assert.equal(cleanText('Read [the docs](https://x.dev) first.'), 'Read the docs first.');
});

test('strips headings, bullets, quotes and emphasis', () => {
  const md = '# Title\n- **bold** item\n> quoted _text_\n* `code` word';
  assert.equal(cleanText(md), 'Title\nbold item\nquoted text\ncode word');
});

test('does not eat asterisks or underscores inside words or math', () => {
  assert.equal(cleanText('snake_case_name and 2 * 3 * 4'), 'snake_case_name and 2 * 3 * 4');
});

test('reads tables as comma lists', () => {
  const md = '| Name | Age |\n|---|---|\n| Ann | 30 |';
  assert.equal(cleanText(md), 'Name, Age.\nAnn, 30.');
});

test('removes horizontal rules and normalizes whitespace', () => {
  assert.equal(cleanText('One.\n\n---\n\n\n\nTwo.   Three.'), 'One.\n\nTwo. Three.');
});

test('handles empty and non-string input', () => {
  assert.equal(cleanText(''), '');
  assert.equal(cleanText(null), '');
});

test('removes citation and footnote markers', () => {
  assert.equal(cleanText('Paris is big.[1] It grew fast [2, 3] and again [4–6].'), 'Paris is big. It grew fast and again.');
  assert.equal(cleanText('A claim[citation needed] here.[edit]'), 'A claim here.');
  // but keeps real bracketed words and markdown links
  assert.equal(cleanText('See [the docs](https://x.dev) [optional] part.'), 'See the docs [optional] part.');
});

// --- symbols common in AI answers ------------------------------------------

test('emojis are dropped, words around them kept', () => {
  assert.equal(cleanText('✅ Done! 🚀 Ship it 👍🏽'), 'Done! Ship it');
  assert.equal(cleanText('Family: 👨‍👩‍👧 here'), 'Family: here');
  assert.equal(cleanText('Step 1️⃣ first'), 'Step 1 first');
});

test('a line that is only emojis disappears', () => {
  assert.equal(cleanText('Intro\n🎉🎉🎉\nOutro'), 'Intro\n\nOutro'); // a paragraph break
});

test('arrows between words are read as "to"', () => {
  assert.equal(cleanText('Text → speech'), 'Text to speech');
  assert.equal(cleanText('input -> output'), 'input to output');
  assert.equal(cleanText('A ⇒ B'), 'A to B');
});

test('a standalone & is read as "and"', () => {
  assert.equal(cleanText('Tom & Jerry'), 'Tom and Jerry');
  assert.equal(cleanText('R&D stays'), 'R&D stays');
});

test('bullet and check-mark symbols at line start are dropped', () => {
  assert.equal(cleanText('▪ one\n◦ two\n✓ three\n☐ four'), 'one\ntwo\nthree\nfour');
});

test('ordinary punctuation and numbers are untouched', () => {
  assert.equal(cleanText('It costs $1,299 (about 20% more).'), 'It costs $1,299 (about 20% more).');
});

test('no stray space before punctuation where an emoji was', () => {
  assert.equal(cleanText('Sounds great 👍.'), 'Sounds great.');
  assert.equal(cleanText('Wow 🎉, nice !'), 'Wow, nice!');
});
