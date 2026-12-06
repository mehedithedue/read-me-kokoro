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
