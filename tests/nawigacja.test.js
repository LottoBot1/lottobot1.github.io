// Testy historii ekranów i okien (nawigacja.js, UX-01 v2.9.26): „Wstecz” wraca do poprzedniego ekranu,
// zamyka otwarte okno, na ekranie startowym wychodzi z aplikacji; odświeżenie nie dubluje wpisów.
const test = require('node:test');
const assert = require('node:assert/strict');
const TN = require('../nawigacja.js');

const VIEWS = ['home', 'gen', 'stats', 'bets', 'rank', 'more', 'account', 'premium'];
const tick = () => new Promise(r => setTimeout(r, 5));

/** Atrapa przeglądarki: lista wpisów historii, popstate wysyłany asynchronicznie jak w prawdziwej przeglądarce. */
function browser(startHash = '', startState = null) {
  const listeners = [];
  const b = {
    entries: [{ state: startState, url: 'https://typer49.pl/' + startHash }], index: 0, exited: false,
    location: {
      get href() { return b.entries[b.index].url; },
      get hash() { const u = b.entries[b.index].url, i = u.indexOf('#'); return i < 0 ? '' : u.slice(i); },
    },
    history: {
      get state() { return b.entries[b.index].state; },
      pushState(s, _t, url) { b.entries.splice(b.index + 1); b.entries.push({ state: structuredClone(s), url: b.resolve(url) }); b.index++; },
      replaceState(s, _t, url) { b.entries[b.index] = { state: structuredClone(s), url: url == null ? b.entries[b.index].url : b.resolve(url) }; },
      go(n) {
        setTimeout(() => {
          const to = b.index + n;
          if (to < 0) { b.exited = true; return; }      // „Wstecz” na pierwszym wpisie = wyjście z aplikacji
          if (to >= b.entries.length) return;
          b.index = to;
          listeners.forEach(f => f({ state: b.entries[b.index].state }));
        }, 0);
      },
      back() { this.go(-1); },
    },
    win: { addEventListener: (n, f) => { if (n === 'popstate') listeners.push(f); } },
    resolve(url) { const base = b.entries[b.index].url.split('#')[0]; return url.startsWith('#') ? base + url : url; },
    /** Zewnętrzna zmiana kotwicy (link, ręcznie wpisany adres): nowy wpis bez stanu + popstate. */
    followHash(hash) { b.history.pushState(null, '', hash); listeners.forEach(f => f({ state: null })); },
  };
  return b;
}

/** Aplikacja w miniaturze: setView jak w app.js (fromHistory = bez nowego wpisu). */
function app(b, start) {
  const a = { view: 'home', shown: [] };
  a.nav = TN.create({
    history: b.history, location: b.location, win: b.win, views: VIEWS,
    currentView: () => a.view, showView: v => a.setView(v, true),
  });
  a.setView = (v, fromHistory = false) => { a.view = v; a.shown.push(v); if (!fromHistory) a.nav.navigate(v); };
  a.nav.init(start || 'home');
  if (start) a.setView(start);
  return a;
}
const back = async b => { b.history.back(); await tick(); };

test('sekwencja ekranów: Start → Zakłady → Zestawy, „Wstecz” wraca po kolei, na Starcie wychodzi', async () => {
  const b = browser(), a = app(b);
  a.setView('bets'); a.setView('gen');
  assert.equal(b.entries.length, 3);
  assert.equal(b.location.hash, '#gen');
  await back(b); assert.equal(a.view, 'bets');
  await back(b); assert.equal(a.view, 'home');
  assert.equal(b.exited, false);
  await back(b); assert.equal(b.exited, true);
});

test('ten sam ekran drugi raz nie dodaje wpisu', () => {
  const b = browser(), a = app(b);
  a.setView('stats'); a.setView('stats');
  assert.equal(b.entries.length, 2);
});

test('powrót na Start zakładką cofa historię do początku – bez pętli, „Wstecz” na Starcie wychodzi', async () => {
  const b = browser(), a = app(b);
  a.setView('bets'); a.setView('gen'); a.setView('home');
  await tick();
  assert.equal(a.view, 'home');
  assert.equal(b.index, 0);
  a.setView('stats');                     // nowa gałąź historii zaczyna się od Startu
  assert.equal(b.entries.length, 2);
  await back(b); assert.equal(a.view, 'home');
  await back(b); assert.equal(b.exited, true);
});

test('nawigacja zaraz po powrocie na Start czeka na przeglądarkę (bez zgubionych wpisów)', async () => {
  const b = browser(), a = app(b);
  a.setView('bets'); a.setView('home'); a.setView('more');   // „Więcej” kliknięte, zanim history.go się skończy
  await tick();
  assert.equal(b.index, 1);
  assert.equal(b.entries[1].state.view, 'more');
  await back(b); assert.equal(a.view, 'home');
});

test('odświeżenie strony nie dubluje wpisów i zachowuje głębokość', async () => {
  const b = browser(), a = app(b);
  a.setView('bets'); a.setView('stats');
  const before = b.entries.length;
  const a2 = app(b, 'stats');             // nowa strona na tym samym wpisie (history.state przetrwał)
  assert.equal(b.entries.length, before);
  assert.equal(a2.nav.state.depth, 2);
  await back(b); assert.equal(a2.view, 'bets');
  await back(b); assert.equal(a2.view, 'home');
});

test('okno otwarte: „Wstecz” zamyka je jak „Anuluj” i zostaje na tym samym ekranie', async () => {
  const b = browser(), a = app(b);
  a.setView('gen');
  let closed = 0;
  a.nav.openModal(() => { closed++; });
  assert.equal(b.entries.length, 3);
  await back(b);
  assert.equal(closed, 1);
  assert.equal(a.view, 'gen');
  await back(b); assert.equal(a.view, 'home');
});

test('okno zamknięte przyciskiem usuwa swój wpis – kolejne „Wstecz” zmienia ekran', async () => {
  const b = browser(), a = app(b);
  a.setView('bets');
  let closedByBack = 0;
  a.nav.openModal(() => { closedByBack++; });
  a.nav.closeModal();
  await tick();
  assert.equal(b.index, 1);
  assert.equal(closedByBack, 0);
  a.setView('more');                      // nowy ekran zastępuje wpis okna
  assert.equal(b.entries.length, 3);
  await back(b); assert.equal(a.view, 'bets');
});

test('okno i od razu zmiana ekranu (np. po akceptacji) – historia bez wpisu okna', async () => {
  const b = browser(), a = app(b);
  a.nav.openModal(() => {});
  a.nav.closeModal(); a.setView('rank');
  await tick();
  assert.deepEqual(b.entries.map(e => e.state.view), ['home', 'rank']);
  assert.ok(!b.entries.some(e => e.state.modal));
});

test('start z kotwicą #bets (powiadomienie): pierwszy wpis to Zakłady, „Wstecz” wychodzi', async () => {
  const b = browser('#bets'), a = app(b, 'bets');
  assert.equal(b.entries.length, 1);
  assert.equal(b.entries[0].state.view, 'bets');
  await back(b); assert.equal(b.exited, true);
  assert.equal(a.view, 'bets');
});

test('link #join=KOD: wpis dostaje stan, zastąpienie adresu #rank bez nowego wpisu', async () => {
  const b = browser('#join=ABCD1234'), a = app(b);
  assert.equal(b.entries.length, 1);
  a.nav.replaceHash('#rank');
  a.setView('rank');
  assert.equal(b.entries.length, 1);
  assert.equal(b.location.hash, '#rank');
  assert.equal(b.history.state.view, 'rank');
});

test('kotwica z zewnątrz w trakcie działania: ekran z kotwicy, „Wstecz” wraca', async () => {
  const b = browser(), a = app(b);
  a.setView('gen');
  b.followHash('#more');
  assert.equal(a.view, 'more');
  assert.equal(b.history.state.view, 'more');
  a.setView('more');                      // hashchange w app.js – ten sam ekran, bez nowego wpisu
  assert.equal(b.entries.length, 3);
  await back(b); assert.equal(a.view, 'gen');
});

test('okno przed pierwszym dotknięciem ekranu (np. „Co nowego” przy starcie): bez wpisu, zamknięcie bez cofania', async () => {
  const b = browser();
  let active = false;
  const a = { view: 'home' };
  a.nav = TN.create({ history: b.history, location: b.location, win: b.win, views: VIEWS,
    currentView: () => a.view, showView: v => { a.view = v; }, canPush: () => active });
  a.nav.init('home');
  a.nav.openModal(() => {});
  assert.equal(b.entries.length, 1);       // Chrome pominąłby taki wpis przy „Wstecz”
  a.nav.closeModal();
  await tick();
  assert.equal(b.index, 0);
  assert.equal(b.exited, false);
  active = true;                           // po dotknięciu – okno dostaje wpis jak zwykle
  a.nav.openModal(() => {});
  assert.equal(b.entries.length, 2);
});

test('odświeżenie z otwartym oknem: wpis okna wraca do zwykłego ekranu', () => {
  const b = browser(), a = app(b);
  a.setView('bets'); a.nav.openModal(() => {});
  app(b, 'bets');
  assert.equal(b.history.state.modal, undefined);
  assert.equal(b.history.state.view, 'bets');
});
