// Testy wyniku na karcie zakładu (karta.js, UX-02 v2.9.26): Lotto i Lotto Plus w osobnych, podpisanych wierszach.
const test = require('node:test');
const assert = require('node:assert/strict');
const TK = require('../karta.js');

test('1 trafienie w Lotto i 1 w Plusie: dwa wiersze, każdy z własnym trafieniem i odmianą', () => {
  const b = { nums: [3, 11, 20, 30, 40, 45], plus: true };
  const e = { status: 'done', hl: [11], hp: [3], best: 1 };
  assert.deepEqual(TK.rows(b, e), [
    { game: 'lotto', label: 'Lotto', hits: [11], text: '1 trafienie (11)' },
    { game: 'lottoplus', label: 'Lotto Plus', hits: [3], text: '1 trafienie (3)' },
  ]);
});

test('odmiana: 0 trafień, 2–4 trafienia, 5 trafień', () => {
  assert.equal(TK.hitsText([]), '0 trafień');
  assert.equal(TK.hitsText([1, 2]), '2 trafienia (1, 2)');
  assert.equal(TK.hitsText([1, 2, 3, 4]), '4 trafienia (1, 2, 3, 4)');
  assert.equal(TK.hitsText([1, 2, 3, 4, 5]), '5 trafień (1, 2, 3, 4, 5)');
});

test('zakład bez Plusa: jeden wiersz Lotto (jak dotąd)', () => {
  const r = TK.rows({ plus: false }, { status: 'done', hl: [5, 7], hp: null });
  assert.equal(r.length, 1);
  assert.equal(r[0].text, '2 trafienia (5, 7)');
});

test('Plus bez wyników tego dnia: wiersz „brak wyników” bez podświetlenia', () => {
  const r = TK.rows({ plus: true }, { status: 'done', hl: [], hp: null, plusMissing: true });
  assert.equal(r[1].label, 'Lotto Plus');
  assert.equal(r[1].hits, null);
  assert.equal(r[1].text, 'brak wyników');
});

test('zakład nierozliczony: bez wierszy wyniku', () => {
  assert.deepEqual(TK.rows({ plus: true }, { status: 'pending' }), []);
  assert.deepEqual(TK.rows({ plus: true }, { status: 'waiting' }), []);
});
