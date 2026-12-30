// Testy reguł dostępu (dostep.js) – Etap 4, krok 4: logowanie wymagane do zapisywania.
// Uruchomienie: node --test tests/*.test.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const D = require('../dostep.js');

const NOW = Date.parse('2026-11-20T12:00:00Z');
const DAY = 24 * 3600 * 1000;
const iso = ms => new Date(ms).toISOString();
const set = (nums, extra = {}) => ({ nums, method: 'stat', base: 'lotto', plus: true, ...extra });

test('bez konta: Start, Statystyki, Generator i Więcej; z kontem: Zakłady i Ranking', () => {
  for (const v of ['home', 'stats', 'gen', 'more', 'account', 'premium']) assert.equal(D.needsAccountView(v), false, v);
  for (const v of ['bets', 'rank']) assert.equal(D.needsAccountView(v), true, v);
});

test('funkcje wymagające konta: zapis, bilans, grupy, powiadomienia, systemy, import i eksport', () => {
  for (const f of ['save', 'bilans', 'groups', 'push', 'systems', 'import', 'export']) assert.equal(D.needsAccount(f), true, f);
  for (const f of ['generate', 'check', 'stats', 'manualDraw']) assert.equal(D.needsAccount(f), false, f);
});

test('poprawny zestaw: 6 różnych liczb 1–49', () => {
  assert.equal(D.validSet(set([1, 2, 3, 4, 5, 49])), true);
  assert.equal(D.validSet(set([1, 2, 3, 4, 5])), false);
  assert.equal(D.validSet(set([1, 2, 3, 4, 5, 50])), false);
  assert.equal(D.validSet(set([0, 2, 3, 4, 5, 6])), false);
  assert.equal(D.validSet(set([1, 1, 3, 4, 5, 6])), false);
  assert.equal(D.validSet(set([1, 2, 3, 4, 5, 6.5])), false);
  assert.equal(D.validSet(set([1, 2, 3, 4, 5, 6], { base: 'inne' })), false);
  assert.equal(D.validSet(null), false);
});

test('zestaw czekający na logowanie zapisuje się do 7 dni, potem wygasa', () => {
  const sets = [set([1, 2, 3, 4, 5, 6])];
  assert.deepEqual(D.pendingSets({ sets, at: iso(NOW - 1000) }, NOW), sets);
  assert.deepEqual(D.pendingSets({ sets, at: iso(NOW - 7 * DAY) }, NOW), sets);          // równo 7 dni
  assert.equal(D.pendingSets({ sets, at: iso(NOW - 7 * DAY - 1) }, NOW), null);          // po 7 dniach
  assert.equal(D.pendingSets({ sets, at: iso(NOW + 2 * DAY) }, NOW), null);              // data z przyszłości
  assert.equal(D.pendingSets({ sets, at: 'zła data' }, NOW), null);
  assert.equal(D.pendingSets(null, NOW), null);
});

test('zestaw czekający: błędne zestawy są pomijane, pusta lista = nic do zapisania', () => {
  const ok = set([7, 14, 21, 28, 35, 42]);
  assert.deepEqual(D.pendingSets({ sets: [ok, set([1, 2, 3])], at: iso(NOW) }, NOW), [ok]);
  assert.equal(D.pendingSets({ sets: [set([1, 2, 3])], at: iso(NOW) }, NOW), null);
  assert.equal(D.pendingSets({ sets: [], at: iso(NOW) }, NOW), null);
});

test('kod zaproszenia do grupy czeka na zalogowanie najwyżej 7 dni', () => {
  assert.equal(D.pendingJoin({ code: 'AB12CD34', at: iso(NOW - DAY) }, NOW), 'AB12CD34');
  assert.equal(D.pendingJoin({ code: 'AB12CD34', at: iso(NOW - 8 * DAY) }, NOW), null);
  assert.equal(D.pendingJoin({ code: 'ab<script>', at: iso(NOW) }, NOW), null);
  assert.equal(D.pendingJoin({ code: 'A1', at: iso(NOW) }, NOW), null);
});

test('przeniesiony zakład dostaje prefiks dev- (max 40 znaków), godzina zapisania bez zmian', () => {
  assert.equal(D.movedId('k3x9a'), 'dev-k3x9a');
  assert.equal(D.movedId('dev-k3x9a'), 'dev-k3x9a');                // drugi raz bez podwójnego prefiksu
  assert.equal(D.movedId('x'.repeat(40)).length, 40);
  const b = { id: 'abc123', t: '2026-11-01T10:00:00.000Z', nums: [1, 2, 3, 4, 5, 6], played: true, synced: true, moved: true };
  const m = D.toMoved(b);
  assert.equal(m.id, 'dev-abc123');
  assert.equal(m.t, b.t);
  assert.equal(m.played, true);
  assert.equal('synced' in m, false);
  assert.equal('moved' in m, false);
});

test('przy starcie: zakłady na urządzeniu bez właściciela konta to zakłady gościa', () => {
  const bets = [{ id: 'a', nums: [1, 2, 3, 4, 5, 6] }, { id: 'b', nums: [7, 8, 9, 10, 11, 12] }];
  assert.deepEqual(D.splitLegacy(bets, null), { account: [], guest: bets });
  assert.deepEqual(D.splitLegacy(bets, 'uuid-wlasciciela'), { account: bets, guest: [] });
});

test('łączenie zakładów gościa bez duplikatów', () => {
  const g = [{ id: 'a' }, { id: 'b' }];
  assert.deepEqual(D.mergeGuest(g, [{ id: 'b' }, { id: 'c' }]).map(b => b.id), ['a', 'b', 'c']);
});

test('ekran 18+: potwierdzenie zapamiętane na urządzeniu', () => {
  const now = Date.parse('2026-11-22T18:00:00Z');
  const rec = D.adultRecord(now);
  assert.equal(D.ADULT_KEY, 'typer.adult');
  assert.deepEqual(rec, { v: 1, at: '2026-11-22T18:00:00.000Z' });
  assert.equal(D.adultConfirmed(rec, now), true);
  assert.equal(D.adultConfirmed(rec, now + 400 * 24 * 3600 * 1000), true, 'nie wygasa');
});

test('ekran 18+: brak, uszkodzony lub z przyszłości zapis = pokaż ekran', () => {
  const now = Date.parse('2026-11-22T18:00:00Z');
  for (const rec of [null, undefined, {}, { v: 2, at: '2026-11-22T18:00:00Z' }, { v: 1 }, { v: 1, at: 'jutro' }, '1', true]) {
    assert.equal(D.adultConfirmed(rec, now), false, JSON.stringify(rec));
  }
  assert.equal(D.adultConfirmed({ v: 1, at: '2026-11-25T18:00:00Z' }, now), false, 'z przyszłości');
});

// v2.9.30: zmiana konta – co z listą zakładów na ekranie karty
test('accountSwitch: lista innego konta jest zawsze podmieniana, cudza pamięć nienaruszona', () => {
  const sw = (userId, event, listOwner, storedOwner) => { const r = D.accountSwitch({ userId, event, listOwner, storedOwner }); return [r.list, r.write, r.sync]; };
  assert.deepEqual(sw('A', 'SIGNED_IN', null, null), ['keep', true, true], 'pierwsze logowanie');
  assert.deepEqual(sw('A', 'SIGNED_IN', 'A', 'A'), ['keep', false, true], 'to samo konto');
  assert.deepEqual(sw('A', 'TOKEN_REFRESHED', 'A', 'A'), ['keep', false, false]);
  assert.deepEqual(sw('B', 'SIGNED_IN', 'A', 'A'), ['empty', true, true], 'A → B wprost');
  assert.deepEqual(sw('B', 'PASSWORD_RECOVERY', 'A', 'A'), ['empty', true, true], 'link do nowego hasła B');
  assert.deepEqual(sw('B', 'SIGNED_IN', 'A', null), ['empty', true, true], 'inna karta już wylogowała A');
  assert.deepEqual(sw('B', 'SIGNED_OUT', 'A', 'B'), ['stored', false, true], 'inna karta już zalogowała B');
  assert.deepEqual(sw('A', 'SIGNED_IN', null, 'A'), ['stored', false, true], 'karta gościa, A zalogowane w innej karcie');
  assert.deepEqual(sw('A', 'SIGNED_IN', 'A', null), ['keep', true, true], 'powrót A po wylogowaniu w innej karcie');
  assert.deepEqual(sw('A', 'SIGNED_IN', 'A', 'B'), ['keep', true, true], 'spóźnione zdarzenie A – następne zdarzenie B podmieni listę');
  assert.deepEqual(sw(null, 'SIGNED_OUT', 'A', 'A'), ['empty', true, false], 'wylogowanie');
  assert.deepEqual(sw(null, 'SIGNED_OUT', 'A', null), ['empty', false, false], 'inna karta już wylogowała');
  assert.deepEqual(sw(null, 'SIGNED_OUT', 'A', 'B'), ['empty', false, false], 'spóźniona karta nie rusza danych B');
  assert.deepEqual(sw(null, 'SIGNED_OUT', null, null), ['keep', false, false], 'gość');
});
