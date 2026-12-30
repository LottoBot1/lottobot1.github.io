// Testy ekranu Start v2 (start.js, v2.9.28): stan karty głównej wg czasu losowania i pobrania wyników, chip, offline.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const S = require('../start.js');
const read = f => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

const at = iso => new Date(iso);
const D = (date, extra = {}) => ({ no: 1, date, nums: [1, 2, 3, 4, 5, 6], ...extra });
const st = (iso, date, extra) => S.cardState({ now: at(iso), online: true, latest: date ? D(date, extra) : null });

test('zima: „Wyniki losowania” od pobrania wyników do 24 h po losowaniu (22:00 = 21:00 UTC)', () => {
  assert.equal(st('2026-12-19T20:59:59Z', '2026-12-17'), 'before');   // tuż przed losowaniem
  assert.equal(st('2026-12-19T21:30:00Z', '2026-12-17'), 'before');   // po losowaniu, wyników jeszcze nie ma
  assert.equal(st('2026-12-19T21:30:00Z', '2026-12-19'), 'after');    // wyniki pobrane
  assert.equal(st('2026-12-20T20:59:59Z', '2026-12-19'), 'after');
  assert.equal(st('2026-12-20T21:00:00Z', '2026-12-19'), 'before');   // minęły 24 h
});

test('lato: ta sama zasada, 22:00 = 20:00 UTC', () => {
  assert.equal(st('2026-07-14T20:00:00Z', '2026-07-14'), 'after');
  assert.equal(st('2026-07-15T19:59:59Z', '2026-07-14'), 'after');
  assert.equal(st('2026-07-15T20:00:00Z', '2026-07-14'), 'before');
});

test('noc zmiany czasu (24/25.10.2026): 24 h liczone jako upływ czasu, nie godziny zegara', () => {
  assert.equal(st('2026-10-25T19:59:59Z', '2026-10-24'), 'after');
  assert.equal(st('2026-10-25T20:00:00Z', '2026-10-24'), 'before');
});

test('brak danych, wynik wpisany ręcznie i data z przyszłości: licznik', () => {
  assert.equal(st('2026-12-19T21:30:00Z', null), 'before');
  assert.equal(st('2026-12-19T21:30:00Z', '2026-12-19', { manual: true, no: null }), 'before');
  assert.equal(st('2026-12-19T12:00:00Z', '2026-12-19'), 'before');
});

test('offline ma pierwszeństwo przed każdym innym stanem', () => {
  assert.equal(S.cardState({ now: at('2026-12-19T21:30:00Z'), online: false, latest: D('2026-12-19') }), 'offline');
  assert.equal(S.cardState({ now: at('2026-12-19T21:30:00Z'), online: false, latest: null }), 'offline');
});

test('licznik: dni z odmianą, po terminie zera', () => {
  const t = at('2026-12-22T21:00:00Z');
  assert.deepEqual(S.countdown(t, at('2026-12-21T17:10:05Z')), { d: 1, h: 3, m: 49, s: 55, dayWord: 'dzień' });
  assert.equal(S.countdown(t, at('2026-12-20T20:00:00Z')).dayWord, 'dni');
  assert.deepEqual(S.countdown(t, at('2026-12-22T20:59:59Z')), { d: 0, h: 0, m: 0, s: 1, dayWord: 'dni' });
  assert.deepEqual(S.countdown(t, at('2026-12-23T00:00:00Z')), { d: 0, h: 0, m: 0, s: 0, dayWord: 'dni' });
});

test('chip: tylko z kontem i z rozliczonymi zakładami, bez kwot i słowa „wygrana”', () => {
  assert.equal(S.chipText({ account: false, settled: 2, best: 2 }), null);
  assert.equal(S.chipText({ account: true, settled: 0, best: 0 }), null);
  assert.equal(S.chipText({ account: true, settled: 2, best: 2 }), 'Twoje zakłady rozliczone: 2 · najwięcej trafień: 2');
  assert.equal(S.chipText({ account: true, settled: 5, best: 0 }), 'Twoje zakłady rozliczone: 5 · najwięcej trafień: 0');
  assert.doesNotMatch(S.chipText({ account: true, settled: 1, best: 6 }), /wygran|zł/i);
});

test('kafelki „Twoje zakłady”: odmiana 1 / 2–4 / 5+, brak rozliczonych = „–”', () => {
  const words = (pending, settled) => S.tiles({ pending, settled, best: 2 }).map(t => t[1]);
  assert.deepEqual(words(1, 1), ['oczekuje', 'rozliczony', 'najwięcej trafień']);
  assert.deepEqual(words(2, 3), ['oczekują', 'rozliczone', 'najwięcej trafień']);
  assert.deepEqual(words(5, 12), ['oczekuje', 'rozliczonych', 'najwięcej trafień']);
  assert.deepEqual(S.tiles({ pending: 0, settled: 0, best: 0 }).map(t => t[0]), ['0', '0', '–']);
  assert.deepEqual(S.tiles({ pending: 0, settled: 2, best: 0 }).map(t => t[0]), ['0', '2', '0']);
});

test('pasek offline: czas pobrania po polsku niezależnie od strefy urządzenia, bez danych – inny tekst', () => {
  assert.equal(S.offlineText('2026-12-03T21:52:10Z'),
    'Brak internetu. Pokazuję ostatnie zapisane wyniki (pobrane 03.12, 22:52 czasu polskiego). Odświeżę automatycznie po połączeniu.');
  assert.match(S.offlineText('2026-07-14T20:22:00Z'), /pobrane 14\.07, 22:22 czasu/);
  assert.equal(S.offlineText(null), 'Brak internetu. Wyniki pojawią się automatycznie po połączeniu.');
  assert.equal(S.offlineText('zepsute'), 'Brak internetu. Wyniki pojawią się automatycznie po połączeniu.');
});

test('index.html: układ Startu, skróty do istniejących ekranów, start.js przed app.js i w sw.js', () => {
  const html = read('index.html');
  const home = html.slice(html.indexOf('id="view-home"'), html.indexOf('id="view-gen"'));
  const order = ['id="offlineBar"', 'id="hero"', 'class="quick"', 'id="homeBets"', 'id="recentDraws"', 'class="home-foot"'].map(x => home.indexOf(x));
  assert.ok(order.every((v, i) => v > 0 && (i === 0 || v > order[i - 1])), order.join(','));
  assert.deepEqual([...home.matchAll(/class="q" data-goto="(\w+)"/g)].map(m => m[1]), ['more', 'gen', 'stats', 'rank']);
  assert.match(home, /Wyniki są losowe\. Statystyki opisują przeszłość\. 18\+/);
  assert.ok(html.indexOf('src="start.js"') > 0 && html.indexOf('src="start.js"') < html.indexOf('src="app.js"'));
  assert.match(read('sw.js'), /'start\.js'/);
});

test('app.css: „Ogranicz ruch” wyłącza animacje; bez czcionek i obrazków z sieci', () => {
  const css = read('app.css');
  assert.match(css, /prefers-reduced-motion: reduce\) \{\s*\*, \*::before, \*::after \{ animation: none !important; transition: none !important; \}/);
  assert.doesNotMatch(css, /@import|@font-face|url\(/);
});

test('animacja wyników raz na losowanie: numer losowania zapamiętany na urządzeniu (typer.seenDraw)', () => {
  assert.equal(S.SEEN_DRAW_KEY, 'typer.seenDraw');
  assert.equal(S.animDue(7450, null), true);      // pierwszy raz albo brak dostępu do pamięci
  assert.equal(S.animDue(7450, 7450), false);     // ponowne otwarcie aplikacji
  assert.equal(S.animDue(7451, 7450), true);      // nowe losowanie
  assert.equal(S.animDue(7450, 'zepsute'), true);
  assert.equal(S.animDue(undefined, null), false);
});

test('typer.seenDraw: tylko numer (Odp. na P26), jedyny zapis Startu, opisany w privacy.html, poza cloud.js', () => {
  const app = read('app.js');
  const home = app.slice(app.indexOf('const TST ='), app.indexOf('render: GENERATOR'));
  assert.deepEqual(home.match(/store\.set\([^;]*;/g), ['store.set(TST.SEEN_DRAW_KEY, no);']);
  assert.doesNotMatch(home, /localStorage\.|sessionStorage/);
  assert.doesNotMatch(read('cloud.js'), /seenDraw/);
  assert.match(read('privacy.html'), /typer\.seenVersion[^\n]*\n\s*<li><b>Klucz <code>typer\.seenDraw<\/code>:<\/b> przechowuje numer ostatniego losowania/);
});

test('laptop (v2.9.29): klasa .split w index.html, app.js i app.css; układ tylko od 900 px', () => {
  const css = read('app.css');
  assert.match(read('index.html'), /class="card hero split" id="hero"/);
  assert.match(read('app.js'), /classList\.toggle\('split', !after\)/);
  const from = css.indexOf('/* Start na laptopie');
  assert.ok(from > css.indexOf('@media (max-width: 339px)'), 'blok po regułach dla małych telefonów');
  assert.ok(css.indexOf('.hero.split') > css.indexOf('@media (min-width: 900px)', from));
});

test('napis „Konto: adres” w Zakładach: ukryty na starcie, textContent, bez zapisu', () => {
  assert.match(read('index.html'), /id="betsAccount" hidden/);
  const app = read('app.js'), fn = app.slice(app.indexOf('function renderBetsAccount'), app.indexOf('function renderBets()'));
  assert.match(fn, /textContent = email/);
  assert.doesNotMatch(fn, /innerHTML|store\.set|localStorage|sessionStorage/);
});
