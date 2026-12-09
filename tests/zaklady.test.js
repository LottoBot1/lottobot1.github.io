// Testy sprawdzania zakładów z plików i z pamięci urządzenia (zaklady.js, Q1-02 i Q1-04, v2.9.20).
// Uruchomienie: node --test tests/*.test.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Z = require('../zaklady.js');
const { parsePrize } = require('../bilans.js');

let seq = 0;
const newId = () => 'gen' + String(++seq).padStart(5, '0');
const ok = { id: 'imp-0001', t: '2026-12-01T10:00:00.000Z', nums: [6, 5, 4, 3, 2, 1] };

test('poprawny zakład z pliku: liczby posortowane, pola domyślne', () => {
  const b = Z.cleanImported(ok, newId);
  assert.deepEqual(b.nums, [1, 2, 3, 4, 5, 6]);
  assert.equal(b.id, 'imp-0001');
  assert.equal(b.t, '2026-12-01T10:00:00.000Z');
  assert.equal(b.base, 'lotto');
  assert.equal(b.method, 'import');
  assert.equal(b.played, false);
});

test('zła data → pominięty', () => {
  for (const t of ['2026-13-45', 'jutro', '', null, undefined, {}, '1900-01-01T00:00:00Z', '9999-01-01'])
    assert.equal(Z.cleanImported({ ...ok, t }, newId), null, `t=${String(t)}`);
});

test('złe liczby → pominięty', () => {
  const bad = [
    [0, 50, 50, 'abc', -1, 2.5], [7, 7, 7, 7, 7, 7], [1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6, 7],
    [1, 2, 3, 4, 5, 50], [0, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, null], [[1], [2], [3], [4], [5], [6]],
    [1, 2, 3, 4, 5, '6x'], [1, 2, 3, 4, 5, '1e1'], 'abc', null,
  ];
  for (const nums of bad) assert.equal(Z.cleanImported({ ...ok, nums }, newId), null, JSON.stringify(nums));
  assert.deepEqual(Z.cleanImported({ ...ok, nums: ['1', '2', '3', '4', '5', '49'] }, newId).nums, [1, 2, 3, 4, 5, 49]);
});

test('id: brak → nowe; za krótkie, za długie albo nie napis → pominięty', () => {
  assert.equal(Z.cleanImported({ ...ok, id: undefined }, newId).id.startsWith('gen'), true);
  assert.equal(Z.cleanImported({ ...ok, id: 'abc' }, newId), null);
  assert.equal(Z.cleanImported({ ...ok, id: 'x'.repeat(41) }, newId), null);
  assert.equal(Z.cleanImported({ ...ok, id: 12345 }, newId), null);
  assert.equal(Z.cleanImported({ ...ok, id: 'x'.repeat(40) }, newId).id.length, 40);
});

test('cudzysłów w id: zakład przyjęty (id jak w pliku), a app.js wstawia go do HTML tylko przez esc()', () => {
  const b = Z.cleanImported({ ...ok, id: 'a"><img src=x onerror=alert(1)>' }, newId);
  assert.ok(b, 'id ma 4–40 znaków – baza też je przyjmie');
  const app = fs.readFileSync(path.join(__dirname, '..', 'app.js'), 'utf8');
  assert.match(app, /data-prize="\$\{esc\(b\.id\)\}"/, 'Q1-04: data-prize zabezpieczone esc()');
  assert.doesNotMatch(app, /="\$\{b\.id\}"/, 'nigdzie b.id bez esc() w atrybucie');
});

test('importList liczy pominięte; kwota wygranej z pliku tylko poprawna', () => {
  const r = Z.importList([
    ok,
    { ...ok, id: 'imp-0002', t: '2026-13-45' },
    { ...ok, id: 'imp-0003', nums: [1, 1, 2, 3, 4, 5] },
    { ...ok, id: 'x'.repeat(60) },
    { ...ok, id: 'imp-0004', prize: '24,00', played: true },
    { ...ok, id: 'imp-0005', prize: 'dużo' },
    null, 'tekst',
  ], newId, parsePrize);
  assert.equal(r.bets.length, 3);
  assert.equal(r.skipped, 5);
  assert.equal(r.bets.find(b => b.id === 'imp-0004').prize, 24);
  assert.equal('prize' in r.bets.find(b => b.id === 'imp-0005'), false);
  assert.deepEqual(Z.importList('nie lista', newId), { bets: [], skipped: 0 });
});

test('splitStored: zły wpis w pamięci nie trafia na ekran, ale nie jest gubiony', () => {
  const stored = [ok, { id: 'bad-t1', t: '2026-13-45', nums: [1, 2, 3, 4, 5, 6] }, { id: 'bad-n', t: ok.t, nums: [0, 50, 50, 'abc', -1, 2.5] },
    { id: 'kr', t: ok.t, nums: [1, 2, 3, 4, 5, 6] }];
  const { ok: good, bad } = Z.splitStored(stored);
  assert.deepEqual(good.map(b => b.id), ['imp-0001', 'kr'], 'krótkie id ze starszej wersji nadal widoczne');
  assert.deepEqual(bad.map(b => b.id), ['bad-t1', 'bad-n']);
  assert.deepEqual(Z.splitStored(null), { ok: [], bad: [] });
});
