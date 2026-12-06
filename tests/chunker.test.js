const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chunkText, splitSentences } = require('../extension/lib/chunker.js');

test('does not split after abbreviations, initials or decimals', () => {
  const s = splitSentences('Dr. Smith uses tools, e.g. hammers. Pi is 3.14 today. J. R. Tolkien wrote it.');
  assert.deepEqual(s, [
    'Dr. Smith uses tools, e.g. hammers.',
    'Pi is 3.14 today.',
    'J. R. Tolkien wrote it.',
  ]);
});

test('adds a full stop to headings so they get a pause', () => {
  assert.deepEqual(splitSentences('Introduction\nThis is text.'), ['Introduction.', 'This is text.']);
});

test('merges very short sentences with the next one', () => {
  assert.deepEqual(chunkText('One. Two. Three.'), ['One. Two. Three.']);
  assert.deepEqual(chunkText('Hello! This sentence is long enough to stand on its own. And so is this one, clearly.'),
    ['Hello! This sentence is long enough to stand on its own.', 'And so is this one, clearly.']);
});

test('keeps every chunk within max and never breaks a word', () => {
  const words = Array.from({ length: 400 }, (_, i) => `word${i}`);
  const text = `${words.join(' ')}.`; // one huge sentence
  const chunks = chunkText(text);
  assert.ok(chunks.length > 1);
  for (const c of chunks) assert.ok(c.length <= 250, `too long: ${c.length}`);
  assert.equal(chunks.join(' '), text); // nothing lost, no word split
});

test('gives one chunk per normal sentence', () => {
  const sentence = 'This sentence is about sixty characters long, more or less. ';
  const chunks = chunkText(sentence.repeat(5));
  assert.equal(chunks.length, 5);
  assert.ok(chunks.every((c) => c === sentence.trim()));
});

test('returns no chunks for empty text', () => {
  assert.deepEqual(chunkText('   '), []);
  assert.deepEqual(chunkText(undefined), []);
});
