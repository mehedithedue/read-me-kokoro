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

test('merges short sentences up to the target size', () => {
  const chunks = chunkText('One. Two. Three.');
  assert.deepEqual(chunks, ['One. Two. Three.']);
});

test('keeps every chunk within max and never breaks a word', () => {
  const words = Array.from({ length: 400 }, (_, i) => `word${i}`);
  const text = `${words.join(' ')}.`; // one huge sentence
  const chunks = chunkText(text, { min: 150, max: 300 });
  assert.ok(chunks.length > 1);
  for (const c of chunks) assert.ok(c.length <= 300, `too long: ${c.length}`);
  assert.equal(chunks.join(' '), text); // nothing lost, no word split
});

test('splits long text into 150–300 character chunks', () => {
  const sentence = 'This sentence is about sixty characters long, more or less. ';
  const chunks = chunkText(sentence.repeat(20));
  for (const c of chunks.slice(0, -1)) {
    assert.ok(c.length >= 150 && c.length <= 300, `bad size ${c.length}`);
  }
});

test('returns no chunks for empty text', () => {
  assert.deepEqual(chunkText('   '), []);
  assert.deepEqual(chunkText(undefined), []);
});
