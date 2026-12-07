const { test } = require('node:test');
const assert = require('node:assert/strict');
const { findQaParts, isQaArea } = require('../extension/config/siteSelectors.js');

// A tiny stand-in for a Stack Exchange question page.
function el(name, classes = [], children = {}) {
  return {
    name,
    classList: { contains: (c) => classes.includes(c) },
    querySelector: (sel) => children[sel] || null,
    closest: () => null,
  };
}
function questionPage({ answers = 2, acceptedIndex = -1, question = true } = {}) {
  const list = Array.from({ length: answers }, (_, i) =>
    el(`answer${i + 1}`, i === acceptedIndex ? ['answer', 'accepted-answer'] : ['answer'],
      { '.js-post-body': el(`body${i + 1}`) }));
  return {
    querySelector: (sel) => ({
      '#question-header h1': el('title'),
      '#question .js-post-body': question ? el('question') : null,
    })[sel] || null,
    querySelectorAll: (sel) => (sel === '#answers .answer' ? list : []),
  };
}

test('Stack Exchange question: title, question, then every answer in page order', () => {
  const parts = findQaParts(questionPage(), 'askubuntu.com');
  assert.deepEqual(parts.map((p) => p.el.name), ['title', 'question', 'body1', 'body2']);
  assert.deepEqual(parts.map((p) => p.label), ['', '', 'Answer 1.', 'Answer 2.']);
});

test('the accepted answer is announced as accepted', () => {
  const parts = findQaParts(questionPage({ answers: 3, acceptedIndex: 0 }), 'stackoverflow.com');
  assert.deepEqual(parts.slice(2).map((p) => p.label), ['Answer 1, accepted.', 'Answer 2.', 'Answer 3.']);
});

test('works on every Stack Exchange site, and only there', () => {
  for (const host of ['stackoverflow.com', 'askubuntu.com', 'superuser.com', 'serverfault.com',
    'math.stackexchange.com', 'unix.stackexchange.com', 'meta.stackoverflow.com', 'mathoverflow.net']) {
    assert.ok(findQaParts(questionPage(), host), host);
  }
  for (const host of ['example.com', 'notstackoverflow.com', 'stackoverflow.com.evil.io']) {
    assert.equal(findQaParts(questionPage(), host), null, host);
  }
});

test('pages without a question (home page, tag lists) are not Q&A', () => {
  assert.equal(findQaParts(questionPage({ question: false }), 'stackoverflow.com'), null);
});

test('a question with no answers yet is still read', () => {
  const parts = findQaParts(questionPage({ answers: 0 }), 'superuser.com');
  assert.deepEqual(parts.map((p) => p.el.name), ['title', 'question']);
});

test('isQaArea: only clicks inside the question or answers count', () => {
  const inside = { nodeType: 1, closest: (sel) => (sel.includes('#answers') ? {} : null) };
  const outside = { nodeType: 1, closest: () => null };
  assert.equal(isQaArea(inside, 'askubuntu.com'), true);
  assert.equal(isQaArea(outside, 'askubuntu.com'), false);
  assert.equal(isQaArea(inside, 'example.com'), false);
});
