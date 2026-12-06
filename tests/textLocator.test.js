const { test } = require('node:test');
const assert = require('node:assert/strict');
const { tokenize, locateChunks } = require('../extension/lib/textLocator.js');
const { cleanText } = require('../extension/lib/textCleaner.js');
const { chunkText } = require('../extension/lib/chunker.js');
const { findLastAiReply } = require('../extension/config/siteSelectors.js');

const words = (text) => tokenize(text);

test('tokenize lower-cases words and keeps apostrophes', () => {
  assert.deepEqual(tokenize("Don't stop, Dr. Who!"), ["don't", 'stop', 'dr', 'who']);
});

test('finds each chunk in reading order', () => {
  const page = 'Intro text here. The cat sat. The dog ran. The cat sat again later.';
  const locs = locateChunks(words(page), ['The cat sat.', 'The dog ran.', 'The cat sat again later.']);
  assert.deepEqual(locs, [
    { start: 3, end: 5 },
    { start: 6, end: 8 },
    { start: 9, end: 13 }, // the second "the cat sat", not the first
  ]);
});

test('survives cleaned text: URLs became "link", code was skipped', () => {
  const page = 'See https://example.com/docs for details. const x = 1; Then we continue reading here.';
  const spoken = ['See link for details.', 'Code block skipped. Then we continue reading here.'];
  const pw = words(page);
  const [a, b] = locateChunks(pw, spoken);
  assert.equal(pw[a.start], 'see');
  assert.equal(pw[a.end], 'details');
  assert.equal(pw[b.start], 'then'); // skipped the "code block skipped" words
  assert.equal(pw[b.end], 'here');
});

test('returns null for a chunk that is not on the page', () => {
  assert.deepEqual(locateChunks(words('alpha beta gamma'), ['nothing like this at all']), [null]);
});

test('works on the full clean → chunk → locate pipeline', () => {
  const page = 'Heading\nFirst sentence of the article is here. Second one follows right after it.\nAnother paragraph with more words to read aloud.';
  const chunks = chunkText(cleanText(page));
  const locs = locateChunks(words(page), chunks);
  assert.ok(locs.every((l) => l !== null), JSON.stringify(locs));
});

test('findLastAiReply picks the newest reply and ignores other sites', () => {
  const fakeDoc = { querySelectorAll: (sel) => (sel.includes('assistant') ? ['old', 'new'] : []) };
  assert.equal(findLastAiReply(fakeDoc, 'chatgpt.com'), 'new');
  assert.equal(findLastAiReply(fakeDoc, 'example.com'), null);
});
