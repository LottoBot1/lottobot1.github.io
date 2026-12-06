// Testy polskiej odmiany po liczebnikach (odmiana.js, T1).
// Uruchomienie: node --test tests/*.test.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { plural, count } = require('../odmiana.js');
const read = f => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

const ZAKLAD = ['zakład', 'zakłady', 'zakładów'];
const TRAF = ['trafienie', 'trafienia', 'trafień'];

test('zakład: 0, 1, 2, 4, 5, 12, 21, 22, 25', () => {
  const want = { 0: 'zakładów', 1: 'zakład', 2: 'zakłady', 4: 'zakłady', 5: 'zakładów',
                 12: 'zakładów', 21: 'zakładów', 22: 'zakłady', 25: 'zakładów' };
  for (const [n, w] of Object.entries(want)) assert.equal(plural(Number(n), ...ZAKLAD), w, `n=${n}`);
});

test('trafienie: 0, 1, 2, 4, 5, 12, 21, 22, 25', () => {
  const want = { 0: 'trafień', 1: 'trafienie', 2: 'trafienia', 4: 'trafienia', 5: 'trafień',
                 12: 'trafień', 21: 'trafień', 22: 'trafienia', 25: 'trafień' };
  for (const [n, w] of Object.entries(want)) assert.equal(plural(Number(n), ...TRAF), w, `n=${n}`);
});

test('count dokleja liczbę', () => {
  assert.equal(count(1, ...ZAKLAD), '1 zakład');
  assert.equal(count(2, ...ZAKLAD), '2 zakłady');
  assert.equal(count(5, ...ZAKLAD), '5 zakładów');
  assert.equal(count(0, ...TRAF), '0 trafień');
  assert.equal(count(22, ...TRAF), '22 trafienia');
});

test('nastki i duże liczby: 13, 14, 112, 114 → forma 5; 102, 1004, 7442 → forma 2', () => {
  for (const n of [13, 14, 112, 113, 114, 7440]) assert.equal(plural(n, ...ZAKLAD), 'zakładów', `n=${n}`);
  for (const n of [102, 1004, 7442, 33]) assert.equal(plural(n, ...ZAKLAD), 'zakłady', `n=${n}`);
});

test('app.js używa wspólnej funkcji, a index.html i sw.js ładują odmiana.js przed app.js', () => {
  const app = read('app.js'), html = read('index.html'), sw = read('sw.js');
  assert.match(app, /TyperOdmiana/);
  assert.doesNotMatch(app, /const plural = \(n, one, few, many\) =>/, 'bez drugiej, lokalnej kopii funkcji');
  assert.ok(html.indexOf('src="odmiana.js"') > 0 && html.indexOf('src="odmiana.js"') < html.indexOf('src="app.js"'));
  assert.match(sw, /'odmiana\.js'/);
});
