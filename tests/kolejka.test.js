// Testy kolejki zmian zakładów (cloud.js: push/remove/flush/fullSync) – Q1-02 i Q1-10 z przeglądu 6.12.2026,
// Q1-03, Q1-05, Q1-11 z pełnego przeglądu 8.12.2026 (v2.9.20), konto w kolejce (v2.9.30) – na końcu pliku.
// cloud.js działa w przeglądarce; tu uruchamiamy go w osobnym kontekście z atrapą Supabase i localStorage.
// Uruchomienie: node --test tests/*.test.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const TD = require('../dostep.js');

const SRC = fs.readFileSync(path.join(__dirname, '..', 'cloud.js'), 'utf8');
const USER = { id: '00000000-0000-4000-8000-0000000000a1' };
const USER_B = { id: '00000000-0000-4000-8000-0000000000b2' };

// Atrapa: każde zapytanie do bets czeka na ręczne rozstrzygnięcie (gate) albo odpowiada od razu wg reply().
// session – kto jest zalogowany na początku (null = nikt), owner – typer.owner zapisany na urządzeniu.
// share – druga karta tej samej przeglądarki: wspólna pamięć, sesja i serwer.
function setup({ queue, reply, session = USER, owner, share } = {}) {
  const store = share ? share.store : new Map();
  if (queue) store.set('typer.queue', JSON.stringify(queue));
  if (owner) store.set('typer.owner', JSON.stringify(owner));
  const auth = share ? share.auth : { session: session ? { user: session } : null };
  let cb = null;                            // zdarzenia każda karta dostaje osobno
  const calls = share ? share.calls : [];
  const remote = share ? share.remote : new Map();                 // wiersze „na serwerze”, klucz: konto|id (fullSync czyta je przez select)
  // jak RLS w bazie: wiersz z cudzym user_id jest odrzucany, a odczyt i usuwanie widzą tylko wiersze zalogowanego
  const RLS = { error: { message: 'new row violates row-level security policy for table "bets"', code: '42501' } };
  const me = () => auth.session?.user.id;
  const localStorage = {
    getItem: k => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: k => store.delete(k),
  };
  let gate = null;
  const answer = req => {
    calls.push(req);
    if (gate) return new Promise(res => { gate.push(() => res(reply ? reply(req) : { error: null })); });
    return Promise.resolve(reply ? reply(req) : { error: null });
  };
  const qb = () => {
    const p = {};
    p.upsert = rows => {
      if (rows.some(row => row.user_id !== me())) return Promise.resolve(RLS);
      return answer({ op: 'upsert', ids: rows.map(r => r.id), rows, as: me() })
        .then(r => { if (!r.error) rows.forEach(row => remote.set(row.user_id + '|' + row.id, row)); return r; });
    };
    p.select = () => ({ order: () => ({ range: () => Promise.resolve({ data: [...remote.values()].filter(r => r.user_id === me()), error: null }) }) });
    p.delete = () => {
      const f = {}, as = me();
      const d = { eq: (k, v) => { f[k] = v; return d; },
        then: (a, b) => answer({ op: 'delete', id: f.id, user_id: f.user_id, as })
          .then(r => { if (!r.error && f.user_id === as) remote.delete(as + '|' + f.id); return r; }).then(a, b) };
      return d;
    };
    return p;
  };
  const client = {
    auth: {
      onAuthStateChange: f => { cb = f; return { data: { subscription: { unsubscribe() {} } } }; },
      getSession: async () => ({ data: { session: auth.session } }),
      signOut: async () => { auth.session = null; cb('SIGNED_OUT', null); return { error: null }; },
    },
    from: qb,
    rpc: async () => ({ data: null, error: null }),
  };
  const ctx = {
    console: { warn() {}, log() {}, error() {} }, localStorage,
    navigator: { onLine: true }, setTimeout, clearTimeout, Promise, Date, Math, JSON, Set, Map,
    addEventListener() {},
  };
  ctx.window = ctx;
  ctx.window.APP_CONFIG = { supabaseUrl: 'https://x.invalid', supabaseKey: 'k' };
  ctx.window.supabase = { createClient: () => client };
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);
  const rejected = [];
  return {
    Cloud: ctx.window.Cloud, calls, rejected, remote, store, auth,
    init: (extra = {}) => ctx.window.Cloud.init({ rejected: (n, msg) => rejected.push([n, msg]), ...extra }),
    hold: () => { gate = []; },
    release: () => { const g = gate || []; gate = null; g.forEach(f => f()); },
    queue: () => JSON.parse(localStorage.getItem('typer.queue') || '[]'),
    /** Zdarzenie z biblioteki logowania: user = kto jest teraz zalogowany (null = sesja wygasła, bez „Wyloguj”). */
    emit: (event, user) => { auth.session = user ? { user } : null; cb(event, auth.session); },
    /** To samo zdarzenie w drugiej karcie (dostarczone przez przeglądarkę, sesja jest wspólna). */
    deliver: (event, user) => cb(event, user ? { user } : null),
    /** Zmiana sesji bez zdarzenia (inna karta przeglądarki – zdarzenie przychodzi z opóźnieniem). */
    swapSession: user => { auth.session = user ? { user } : null; },
    setOnline: v => { ctx.navigator.onLine = v; },
    /** Zakłady konta „na serwerze”. */
    cloud: user => [...remote.values()].filter(r => r.user_id === user.id).map(r => r.id).sort(),
  };
}
const bet = (id, played = false) => ({ id, t: '2026-12-06T10:00:00.000Z', nums: [1, 2, 3, 4, 5, 6], method: 'manual', base: 'lotto', plus: false, played });
const tick = () => new Promise(r => setTimeout(r, 0));

test('Q1-02: zmiana zakładu w czasie wysyłki nie ginie (wysyłka [A, B], w trakcie A → A′)', async () => {
  const t = setup();
  await t.init();
  t.hold();
  t.Cloud.push(bet('A'));                  // wysyłka A rusza od razu (czeka na odpowiedź)
  t.Cloud.push(bet('B'));                  // trafia do kolejki za A
  await tick();
  t.release(); await tick(); await tick(); // A wysłane; teraz partia [B]
  t.hold();
  t.Cloud.push(bet('C'));
  await tick();
  // w trakcie wysyłki partii z B (i C) użytkownik zmienia B → B′
  t.Cloud.push(bet('B', true));
  assert.ok(t.queue().some(o => o.bet.id === 'B' && o.bet.played), 'B′ czeka w kolejce');
  t.release();
  await t.Cloud.flush(); await tick(); await t.Cloud.flush();
  const sentB = t.calls.filter(c => c.op === 'upsert').flatMap(c => c.rows).filter(r => r.id === 'B');
  assert.equal(sentB.at(-1).played, true, 'ostatnia wysłana wersja B to B′');
  assert.equal(t.queue().length, 0);
});

test('Q1-02: dokładny scenariusz z raportu – kolejka [A, B] w locie, push(A′) → A′ zostaje i jest wysłane', async () => {
  const t = setup({ owner: USER.id, queue: [{ op: 'upsert', bet: bet('A') }, { op: 'upsert', bet: bet('B') }] });   // stara kolejka bez qid
  await t.init();
  t.hold();
  const f = t.Cloud.flush();               // partia [A, B] w drodze
  await tick();
  assert.deepEqual(t.calls[0].ids, ['A', 'B']);
  t.Cloud.push(bet('A', true));            // A′ – kolejka [B, A′]
  t.release();
  await f;
  await t.Cloud.flush();
  // stara wersja (slice(n)) usuwała A′ razem z wysłanymi [A, B] – A′ nigdy nie trafiało na serwer
  const sentA = t.calls.filter(c => c.op === 'upsert').flatMap(c => c.rows).filter(r => r.id === 'A');
  assert.equal(sentA.length, 2, 'A wysłane, potem A′');
  assert.equal(sentA.at(-1).played, true, 'A′ nie zginęło');
  assert.equal(t.queue().length, 0);
});

test('stara kolejka (bez qid) dostaje identyfikatory i wysyła się w całości', async () => {
  const t = setup({ owner: USER.id, queue: [{ op: 'upsert', bet: bet('A') }, { op: 'delete', id: 'X' }, { op: 'upsert', bet: bet('B') }] });
  await t.init();
  await t.Cloud.flush();
  assert.equal(t.queue().length, 0);
  assert.deepEqual(t.calls.map(c => c.op), ['upsert', 'delete', 'upsert']);
});

test('błąd sieci: kolejka zostaje na później, bez komunikatu o odrzuceniu', async () => {
  const t = setup({ reply: () => ({ error: { message: 'Failed to fetch' } }) });
  await t.init();
  t.Cloud.push(bet('A')); t.Cloud.push(bet('B'));
  await t.Cloud.flush();
  assert.equal(t.queue().length, 2);
  assert.equal(t.rejected.length, 0);
});

test('Q1-10: odrzucona partia → wysyłka pojedynczo; dobre zakłady zapisane, zły pominięty z komunikatem', async () => {
  const bad = { message: 'new row violates check constraint', code: '23514', status: 400 };
  const t = setup({ reply: req => (req.op === 'upsert' && req.ids.includes('ZLY') ? { error: bad } : { error: null }) });
  await t.init();
  t.hold();
  t.Cloud.push(bet('A'));
  await tick();
  t.Cloud.push(bet('ZLY')); t.Cloud.push(bet('B'));
  t.release();
  await t.Cloud.flush(); await t.Cloud.flush();
  assert.equal(t.queue().length, 0, 'kolejka pusta – nic nie wisi w nieskończoność');
  const okIds = t.calls.filter(c => c.op === 'upsert' && c.rows.length === 1 && !c.ids.includes('ZLY')).flatMap(c => c.ids);
  assert.ok(okIds.includes('B'), 'B wysłane pojedynczo mimo błędu w partii');
  assert.equal(t.rejected.length, 1);
  assert.equal(t.rejected[0][0], 1);
});

test('Q1-10: błąd sieci w trakcie wysyłki pojedynczej – niewysłane zostają w kolejce', async () => {
  let n = 0;
  const t = setup({
    owner: USER.id,
    queue: [{ op: 'upsert', bet: bet('A') }, { op: 'upsert', bet: bet('ZLY') }, { op: 'upsert', bet: bet('B') }],
    reply: req => {
      n++;
      if (req.rows.length > 1) return { error: { message: 'bad', code: '23514', status: 400 } };
      if (req.ids[0] === 'ZLY') return { error: { message: 'Failed to fetch' } };
      return { error: null };
    },
  });
  await t.init();
  await t.Cloud.flush();
  assert.deepEqual(t.queue().map(o => o.bet.id), ['ZLY', 'B']);
  assert.ok(n >= 3);
});

// ------------------------------------------------------------------ Q1-03: fullSync i zakłady odrzucone przez serwer
const CHECK = { message: 'new row for relation "bets" violates check constraint "bets_nums_valid"', code: '23514', status: 400 };

test('Q1-03: zakład odrzucony przez serwer nie znika po dwóch synchronizacjach i ma oznaczenie', async () => {
  const t = setup({ reply: req => (req.op === 'upsert' && req.ids.includes('ZLY') ? { error: CHECK } : { error: null }) });
  await t.init();
  let local = [bet('ZLY'), bet('DOBRY')];
  local = await t.Cloud.fullSync(local);
  const zly1 = local.find(b => b.id === 'ZLY');
  assert.ok(zly1, 'po 1. synchronizacji zakład jest na urządzeniu');
  assert.ok(!zly1.synced, 'odrzucony – bez znacznika synced');
  assert.equal(t.Cloud.isRejected('ZLY'), true, 'oznaczenie „nie zapisano na koncie”');
  assert.equal(local.find(b => b.id === 'DOBRY').synced, true, 'przyjęty – synced');
  local = await t.Cloud.fullSync(local);
  assert.ok(local.find(b => b.id === 'ZLY'), 'po 2. synchronizacji zakład nadal jest na urządzeniu');
  assert.ok(local.find(b => b.id === 'DOBRY'), 'przyjęty zakład też');
  assert.ok(t.rejected.length >= 1, 'użytkownik dostał komunikat');
  assert.match(t.rejected[0][1], /6 różnych liczb/, 'komunikat po polsku (Q1-05)');
});

test('Q1-03: brak sieci w czasie fullSync – nowy zakład zostaje bez synced i nie znika', async () => {
  let offline = true;
  const t = setup({ reply: req => (offline && req.op === 'upsert' ? { error: { message: 'Failed to fetch' } } : { error: null }) });
  await t.init();
  let local = await t.Cloud.fullSync([bet('N')]);
  assert.ok(!local.find(b => b.id === 'N').synced);
  assert.equal(t.Cloud.isRejected('N'), false, 'brak sieci to nie odrzucenie');
  offline = false;
  local = await t.Cloud.fullSync(local);
  assert.equal(local.find(b => b.id === 'N').synced, true, 'po powrocie sieci zapisany');
});

test('Q1-03: zakład przyjęty po wcześniejszym odrzuceniu traci oznaczenie', async () => {
  let reject = true;
  const t = setup({ reply: req => (reject && req.op === 'upsert' ? { error: CHECK } : { error: null }) });
  await t.init();
  let local = await t.Cloud.fullSync([bet('X')]);
  assert.equal(t.Cloud.isRejected('X'), true);
  reject = false;
  local = await t.Cloud.fullSync(local);
  assert.equal(t.Cloud.isRejected('X'), false);
  assert.equal(local.find(b => b.id === 'X').synced, true);
});

test('Q1-05: polskie komunikaty dla ograniczeń bets i ogólny tekst dla nieznanych błędów', async () => {
  const msgs = {
    A: { message: 'new row for relation "bets" violates check constraint "bets_id_check"', code: '23514', status: 400 },
    B: { message: 'Some unknown english error', code: 'XX000', status: 400 },
    C: { message: 'Limit 5000 zakładów na konto', code: 'P0001', status: 400 },
    D: { message: 'invalid input syntax for type timestamp with time zone: "2026-13-45"', code: '22007', status: 400 },
  };
  for (const [id, err] of Object.entries(msgs)) {
    const t = setup({ reply: () => ({ error: err }) });
    await t.init();
    t.Cloud.push(bet(id));
    await t.Cloud.flush();
    const m = t.rejected[0][1];
    if (id === 'A') assert.match(m, /identyfikator/);
    if (id === 'B') { assert.doesNotMatch(m, /english/); assert.match(m, /Serwer odrzucił/); }
    if (id === 'C') assert.equal(m, 'Limit 5000 zakładów na konto');
    if (id === 'D') assert.match(m, /data zakładu/);
  }
});

test('Q1-11: updated_at z zegara aplikacji (poprawionego), nie z zegara urządzenia', async () => {
  const t = setup();
  await t.init({ now: () => new Date('2030-01-02T03:04:05.000Z') });
  t.Cloud.push(bet('Z'));
  await t.Cloud.flush();
  const row = t.calls.find(c => c.op === 'upsert').rows[0];
  assert.equal(row.updated_at, '2030-01-02T03:04:05.000Z');
});

// ------------------------------------------------------------------ v2.9.30: zmiany w kolejce należą do konta
const DAY = 24 * 3600 * 1000;
const NOW = Date.parse('2026-12-30T12:00:00.000Z');
const at = days => new Date(NOW - days * DAY).toISOString();
const onList = a => Array.from(a.bets, b => b.id);           // tablica z tego kontekstu (cloud.js działa w vm)
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };

/** Skrót app.js (onAuth, syncNow): o liście i typer.owner decyduje ta sama funkcja co w aplikacji – TD.accountSwitch. */
async function appOn(t, extra = {}) {
  const own = () => JSON.parse(t.store.get('typer.owner') || 'null');
  const stored = () => JSON.parse(t.store.get('lotto2.bets') || '[]');
  const write = (bets, who) => { t.store.set('lotto2.bets', JSON.stringify(bets)); t.store.set('typer.owner', JSON.stringify(who)); };
  const a = { bets: stored() };
  let listOwner = own();
  a.sync = async () => {
    const m = await t.Cloud.fullSync(a.bets, listOwner); if (!m) return;
    a.bets = m; if (own() === listOwner) write(a.bets, listOwner);
  };
  a.add = id => { const b = bet(id); a.bets.unshift(b); t.Cloud.push(b); return b; };
  await t.init({
    now: () => new Date(NOW),
    auth: async (user, event) => {
      const sw = TD.accountSwitch({ userId: user ? user.id : null, event, listOwner, storedOwner: own() });
      if (sw.list !== 'keep') a.bets = sw.list === 'stored' ? stored() : [];
      if (sw.write) write(user ? a.bets : [], user ? user.id : null);
      if (!user || sw.sync) listOwner = user ? user.id : null;
      if (sw.sync) await a.sync();
    },
    ...extra,
  });
  return a;
}
const login = async (t, user) => { t.emit('SIGNED_IN', user); await settle(); };
const expire = async t => { t.emit('SIGNED_OUT', null); await settle(); };   // sesja wygasła, nikt nie kliknął „Wyloguj”

test('konto w kolejce, droga 1: zakład A offline → sesja wygasa → loguje się B: nic nie trafia do B', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.setOnline(false); a.add('zaklad-A'); await settle();
  await expire(t);
  assert.equal(t.Cloud.pending(), 0, 'po wygaśnięciu sesji cudze zmiany nie są pokazywane');
  t.setOnline(true);
  await login(t, USER_B);
  assert.deepEqual(t.cloud(USER_B), [], 'konto B bez cudzych zakładów');
  assert.deepEqual(onList(a), [], 'B nie widzi zakładu A');
  assert.equal(t.Cloud.pending(), 0);
  assert.equal(t.queue().length, 1, 'zmiana A czeka');
});

test('konto w kolejce, droga 2: typer.owner = A, od razu loguje się B: nic nie trafia do B', async () => {
  const t = setup({ session: null, owner: USER.id }); const a = await appOn(t);
  a.add('zaklad-A'); await settle();                 // A „zalogowany na urządzeniu”, sesja niedostępna
  assert.equal(t.Cloud.pending(), 1);
  await login(t, USER_B);
  assert.deepEqual(t.cloud(USER_B), []);
  assert.deepEqual(onList(a), []);
  assert.equal(t.queue().length, 1, 'zmiana A czeka');
});

test('konto w kolejce: powrót A – zakład wysłany raz, z pierwotnym czasem, i widoczny na liście', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.setOnline(false); const b0 = a.add('zaklad-A'); await settle();
  await expire(t); t.setOnline(true);
  await login(t, USER_B);
  a.add('zaklad-B'); await settle();
  await expire(t);
  await login(t, USER);
  assert.deepEqual(t.cloud(USER), ['zaklad-A']);
  assert.deepEqual(t.cloud(USER_B), ['zaklad-B']);
  const rows = t.calls.filter(c => c.op === 'upsert').flatMap(c => c.rows).filter(r => r.id === 'zaklad-A');
  assert.equal(rows.length, 1, 'wysłany dokładnie raz');
  assert.equal(rows[0].created_at, b0.t, 'pierwotny czas zapisu = to samo losowanie');
  assert.deepEqual(onList(a), ['zaklad-A']);
  assert.equal(t.queue().length, 0);
});

test('konto w kolejce: usunięcie zakładu przez A offline nie ginie i nie wykonuje się na koncie B', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  a.add('wspolny-id'); await settle();
  t.setOnline(false); a.bets = []; t.Cloud.remove('wspolny-id'); await settle();
  await expire(t); t.setOnline(true);
  await login(t, USER_B);
  a.add('wspolny-id'); await settle();               // B ma zakład o tym samym id (np. ten sam plik importu)
  assert.deepEqual(t.cloud(USER_B), ['wspolny-id'], 'zakład B zostaje');
  assert.deepEqual(t.cloud(USER), ['wspolny-id'], 'usunięcie A jeszcze czeka');
  await expire(t); await login(t, USER);
  assert.deepEqual(t.cloud(USER), [], 'po powrocie A usunięcie wykonane');
  assert.deepEqual(t.cloud(USER_B), ['wspolny-id']);
});

test('konto w kolejce: „Wyloguj” B usuwa tylko zmiany B, zmiany A czekają dalej', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.setOnline(false); a.add('zaklad-A'); await settle();
  await expire(t);
  await login(t, USER_B);                            // atrapa: logowanie B, zapisy dalej bez internetu
  a.add('zaklad-B'); await settle();
  assert.equal(t.queue().length, 2);
  await t.Cloud.signOut(); await settle();
  assert.deepEqual(t.queue().map(o => o.bet.id), ['zaklad-A']);
  t.setOnline(true);
  await login(t, USER);
  assert.deepEqual(t.cloud(USER), ['zaklad-A']);
  assert.deepEqual(t.cloud(USER_B), []);
});

test('konto w kolejce: „Wyloguj” A i usunięcie konta A kasują zmiany A (jak dotąd)', async () => {
  for (const how of ['signOut', 'deleteAccount']) {
    const t = setup(); const a = await appOn(t);
    await login(t, USER);
    const other = { op: 'upsert', bet: bet('zaklad-B'), qid: 'qb', acc: USER_B.id, at: at(1) };
    t.store.set('typer.queue', JSON.stringify([other]));
    t.setOnline(false); a.add('zaklad-A'); await settle();
    await t.Cloud[how](); await settle();
    assert.deepEqual(t.queue(), [other], how + ': zmiany B zostają');
  }
});

test('konto w kolejce: „Wyloguj” bez aktywnej sesji (offline) kasuje zmiany konta zapamiętanego na urządzeniu', async () => {
  const t = setup({ session: null, owner: USER.id }); const a = await appOn(t);
  a.add('zaklad-A'); await settle();
  await t.Cloud.signOut();
  assert.equal(t.queue().length, 0);
});

test('konto w kolejce: 30 dni – cudze zmiany usuwane przy uruchomieniu, zmiany zalogowanego konta nigdy', async () => {
  const op = (id, user, days) => ({ op: 'upsert', bet: bet(id), qid: 'q-' + id, acc: user.id, at: at(days) });
  const queue = [op('A-31', USER, 31), op('A-29', USER, 29), op('B-31', USER_B, 31), op('B-400', USER_B, 400)];
  const t = setup({ queue, session: null, owner: USER_B.id });
  t.setOnline(false); await appOn(t);
  assert.deepEqual(t.queue().map(o => o.bet.id), ['A-29', 'B-31', 'B-400']);
  const g = setup({ queue, session: null });         // nikt nie jest zalogowany
  g.setOnline(false); await appOn(g);
  assert.deepEqual(g.queue().map(o => o.bet.id), ['A-29']);
});

test('konto w kolejce: data dodania z przyszłości albo nieczytelna nie kasuje zmiany i liczy się od teraz', async () => {
  const q = (id, when) => ({ op: 'upsert', bet: bet(id), qid: 'q-' + id, acc: USER.id, at: when });
  const t = setup({ queue: [q('X', '2031-01-01T00:00:00.000Z'), q('Y', 'zła data')], session: null });
  await appOn(t);
  assert.deepEqual(t.queue().map(o => [o.bet.id, o.at]), [['X', at(0)], ['Y', at(0)]]);
});

test('konto w kolejce: stare wpisy bez identyfikatora należą do typer.owner', async () => {
  const queue = [{ op: 'upsert', bet: bet('stary-1'), qid: 'q1' }, { op: 'upsert', bet: bet('stary-2') }];
  const t = setup({ queue, session: null, owner: USER.id }); await appOn(t);
  await login(t, USER_B);
  assert.deepEqual(t.cloud(USER_B), []);
  await expire(t); await login(t, USER);
  assert.deepEqual(t.cloud(USER), ['stary-1', 'stary-2']);
  assert.equal(t.queue().length, 0);
});

test('konto w kolejce: stare wpisy bez właściciela – niewysyłane, usuwane po 30 dniach od pierwszego uruchomienia', async () => {
  const queue = [{ op: 'upsert', bet: bet('niczyj'), qid: 'q1' }];
  let clock = NOW;
  const t = setup({ queue, session: null });
  await appOn(t, { now: () => new Date(clock) });
  await login(t, USER_B);
  assert.deepEqual(t.cloud(USER_B), [], 'nie wiadomo czyj – nie wysyłamy');
  assert.equal(t.Cloud.pending(), 0, 'ani nie pokazujemy');
  assert.equal(t.queue().length, 1);
  const again = async (days, owner) => {             // kolejne uruchomienie aplikacji po tylu dniach
    clock = NOW + days * DAY;
    const n = setup({ queue: t.queue(), session: null, owner });
    await appOn(n, { now: () => new Date(clock) });
    return n.queue().length;
  };
  assert.equal(await again(29, USER_B.id), 1);
  assert.equal(await again(31, USER_B.id), 0);
  assert.equal(await again(29), 1);
  assert.equal(await again(31), 0, 'także gdy nikt nie jest zalogowany');
});

test('konto w kolejce: konto zmienia się w trakcie wysyłania – reszta zmian A czeka, B nic nie dostaje', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.hold();
  a.add('A-1'); await settle();                      // wysyłka A-1 w drodze
  a.add('A-2');
  t.emit('SIGNED_IN', USER_B); await tick();         // w trakcie loguje się B
  t.release(); await settle();
  assert.deepEqual(t.cloud(USER), ['A-1']);
  assert.deepEqual(t.cloud(USER_B), [], 'A-2 nie poszło na konto B');
  assert.deepEqual(t.queue().map(o => o.bet.id), ['A-2']);
  assert.deepEqual(onList(a), [], 'lista B bez zakładów A');
  a.add('B-1'); await settle();
  assert.deepEqual(t.cloud(USER_B), ['B-1'], 'B wysyła swoje normalnie');
  await login(t, USER);
  assert.deepEqual(t.cloud(USER), ['A-1', 'A-2']);
});

test('konto w kolejce: sesja zmieniona w innej karcie (bez zdarzenia) – zmiana A zostaje, bez komunikatu', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.swapSession(USER_B);
  a.add('zaklad-A'); await settle();
  t.swapSession(null);                               // sesja zniknęła, biblioteka jeszcze tego nie zgłosiła
  t.Cloud.remove('inny-A'); await settle();
  assert.equal(t.calls.length, 0, 'nic nie wysłano z cudzą sesją');
  assert.equal(t.queue().length, 2);
  assert.equal(t.rejected.length, 0);
  assert.equal(t.Cloud.isRejected('zaklad-A'), false);
  t.swapSession(USER); await t.Cloud.flush();
  assert.deepEqual(t.cloud(USER), ['zaklad-A']);
});

test('konto w kolejce: odmowa dostępu (42501, wygasły token) nie wyrzuca zmiany z kolejki', async () => {
  let deny = true;
  const t = setup({ reply: () => (deny ? { error: { message: 'permission denied for table bets', code: '42501' } } : { error: null }) });
  const a = await appOn(t);
  await login(t, USER);
  a.add('zaklad-A'); await settle();
  assert.equal(t.queue().length, 1);
  assert.equal(t.rejected.length, 0);
  deny = false; await t.Cloud.flush();
  assert.deepEqual(t.cloud(USER), ['zaklad-A']);
});

test('konto w kolejce: zawieszona wysyłka A nie blokuje synchronizacji B', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.hold(); a.add('A-1'); await settle();            // odpowiedź dla A nie przychodzi
  t.emit('SIGNED_IN', USER_B); await settle();
  let done = false; t.Cloud.flush().then(() => { done = true; });
  await settle();
  assert.equal(done, true, 'kolejka B nie czeka na A');
});

test('konto w kolejce: ten sam identyfikator zakładu na dwóch kontach – zmiana B nie zastępuje zmiany A', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  t.setOnline(false); a.add('ten-sam'); await settle();
  await expire(t); await login(t, USER_B);
  a.add('ten-sam'); await settle();
  assert.equal(t.queue().length, 2);
  t.setOnline(true); await t.Cloud.flush();
  await expire(t); await login(t, USER);
  assert.deepEqual(t.cloud(USER), ['ten-sam']);
  assert.deepEqual(t.cloud(USER_B), ['ten-sam']);
});

test('konto w kolejce: fullSync nie wysyła listy zakładów innego konta (lista jeszcze A, sesja już B)', async () => {
  const t = setup(); await appOn(t);
  await login(t, USER);
  t.emit('SIGNED_IN', USER_B);                       // onAuth jeszcze się nie wykonał
  const merged = await t.Cloud.fullSync([bet('zaklad-A')]);
  assert.equal(merged, null);
  await settle();
  assert.deepEqual(t.cloud(USER_B), []);
});

test('konto w kolejce: po powrocie A zakład odrzucony przez serwer jest na liście', async () => {
  const t = setup({ reply: req => (req.op === 'upsert' && req.ids.includes('ZLY') ? { error: CHECK } : { error: null }) });
  const a = await appOn(t);
  await login(t, USER);
  t.setOnline(false); a.add('ZLY'); await settle();
  await expire(t); t.setOnline(true);
  await login(t, USER);
  assert.deepEqual(onList(a), ['ZLY'], 'nie znika bez śladu');
  assert.equal(t.Cloud.isRejected('ZLY'), true);
});

test('konto w kolejce: po powrocie A zakład, którego nadal nie da się wysłać, jest na liście bez synced', async () => {
  let down = true;
  const t = setup({ reply: req => (down && req.op === 'upsert' ? { error: { message: 'Failed to fetch' } } : { error: null }) });
  const a = await appOn(t);
  await login(t, USER);
  a.add('czeka'); await settle();
  await expire(t); await login(t, USER);
  assert.deepEqual(onList(a), ['czeka']);
  assert.ok(!a.bets[0].synced);
  down = false; await a.sync();
  assert.deepEqual(t.cloud(USER), ['czeka']);
  assert.equal(a.bets[0].synced, true);
});

test('konto w kolejce: konto zmienia się w trakcie wysyłki pojedynczej (po odrzuconej partii)', async () => {
  const op = id => ({ op: 'upsert', bet: bet(id), qid: 'q-' + id, acc: USER.id, at: at(1) });
  const t = setup({ owner: USER.id, queue: [op('A-1'), op('A-2'), op('A-3')],
    reply: req => (req.rows.length > 1 ? { error: CHECK } : { error: null }) });
  await t.init();
  t.hold(); const f = t.Cloud.flush(); await tick();
  t.release(); t.hold(); await settle();             // partia odrzucona, A-1 w drodze
  t.release(); t.emit('SIGNED_IN', USER_B); await f; await settle();
  assert.deepEqual(t.cloud(USER), ['A-1']);
  assert.deepEqual(t.cloud(USER_B), []);
  assert.deepEqual(t.queue().map(o => o.bet.id), ['A-2', 'A-3'], 'reszta czeka na A');
  assert.equal(t.rejected.length, 0);
});

// Dwie karty: wspólna pamięć i sesja, osobne listy na ekranie. Kolejność obsługi zdarzeń w kartach jest dowolna.
for (const first of [1, 2]) {
  for (const how of ['wylogowanie', 'A → B wprost']) {
    test(`dwie karty (${how}, pierwsza obsługuje karta ${first}): lista A z żadnej karty nie trafia na konto B`, async () => {
      const t1 = setup(), a1 = await appOn(t1); await login(t1, USER);
      const t2 = setup({ share: t1 }), a2 = await appOn(t2);
      t2.deliver('SIGNED_IN', USER); await settle();
      a1.add('A-karta1'); a2.add('A-karta2'); await settle();   // świeże: jeszcze bez „synced” na listach
      const order = first === 1 ? [t1, t2] : [t2, t1];
      const all = async (event, user) => {
        t1.swapSession(user);
        for (const t of order) { t.deliver(event, user); await settle(); }
      };
      if (how === 'wylogowanie') await all('SIGNED_OUT', null);
      await all('SIGNED_IN', USER_B);
      await a1.sync(); await a2.sync();
      assert.deepEqual(t1.cloud(USER_B), []);
      assert.deepEqual([onList(a1), onList(a2)], [[], []]);
      assert.deepEqual(t1.cloud(USER), ['A-karta1', 'A-karta2'], 'zakłady A zostają u A');
      a2.add('B-1'); await settle(); await a1.sync();
      assert.deepEqual([t1.cloud(USER_B), onList(a1)], [['B-1'], ['B-1']]);
    });
  }
}

test('dwie karty: spóźnione wylogowanie A w drugiej karcie nie kasuje listy ani właściciela B', async () => {
  const t1 = setup(), a1 = await appOn(t1); await login(t1, USER);
  const t2 = setup({ share: t1 }), a2 = await appOn(t2);
  t2.deliver('SIGNED_IN', USER); await settle();
  a2.add('A-1'); await settle();
  await expire(t1); await login(t1, USER_B); a1.add('B-1'); await settle(); await a1.sync();
  t2.deliver('SIGNED_OUT', null); await settle();    // karta 2 była uśpiona
  assert.equal(JSON.parse(t1.store.get('typer.owner')), USER_B.id);
  assert.deepEqual(JSON.parse(t1.store.get('lotto2.bets')).map(b => b.id), ['B-1']);
  t2.deliver('SIGNED_IN', USER_B); await settle();
  assert.deepEqual([onList(a2), t1.cloud(USER_B)], [['B-1'], ['B-1']]);
});

test('jedno konto offline → online: bez zmian w działaniu, bez podwójnych zakładów', async () => {
  const t = setup(); const a = await appOn(t);
  await login(t, USER);
  a.add('Z-1'); await settle();
  t.setOnline(false);
  a.add('Z-2'); const z3 = a.add('Z-3');
  z3.played = true; t.Cloud.push(z3);                // zmiana „Zagrany” zastępuje wcześniejszą wersję
  a.bets = a.bets.filter(b => b.id !== 'Z-1'); t.Cloud.remove('Z-1');
  await settle();
  assert.equal(t.Cloud.pending(), 3);
  t.setOnline(true);
  await a.sync(); await a.sync();
  assert.deepEqual(t.cloud(USER), ['Z-2', 'Z-3']);
  assert.deepEqual(onList(a).sort(), ['Z-2', 'Z-3']);
  assert.ok(a.bets.every(b => b.synced));
  assert.equal(a.bets.find(b => b.id === 'Z-3').played, true);
  const sent = t.calls.filter(c => c.op === 'upsert').flatMap(c => c.ids);
  assert.deepEqual(sent, ['Z-1', 'Z-2', 'Z-3'], 'każdy zakład wysłany raz');
  assert.equal(t.queue().length, 0);
});
