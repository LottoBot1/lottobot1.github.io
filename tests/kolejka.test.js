// Testy kolejki zmian zakładów (cloud.js: push/remove/flush/fullSync) – Q1-02 i Q1-10 z przeglądu 6.12.2026,
// Q1-03, Q1-05, Q1-11 z pełnego przeglądu 8.12.2026 (v2.9.20).
// cloud.js działa w przeglądarce; tu uruchamiamy go w osobnym kontekście z atrapą Supabase i localStorage.
// Uruchomienie: node --test tests/*.test.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SRC = fs.readFileSync(path.join(__dirname, '..', 'cloud.js'), 'utf8');
const USER = { id: '00000000-0000-4000-8000-0000000000a1' };

// Atrapa: każde zapytanie do bets czeka na ręczne rozstrzygnięcie (gate) albo odpowiada od razu wg reply().
function setup({ queue, reply } = {}) {
  const store = new Map();
  if (queue) store.set('typer.queue', JSON.stringify(queue));
  const calls = [];
  const remote = new Map();                 // wiersze „na serwerze” (fullSync czyta je przez select)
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
    p.upsert = rows => answer({ op: 'upsert', ids: rows.map(r => r.id), rows })
      .then(r => { if (!r.error) rows.forEach(row => remote.set(row.id, row)); return r; });
    p.select = () => ({ order: () => ({ range: () => Promise.resolve({ data: [...remote.values()], error: null }) }) });
    p.delete = () => { const d = { eq: () => d, then: (a, b) => answer({ op: 'delete' }).then(a, b) }; return d; };
    return p;
  };
  const client = {
    auth: {
      onAuthStateChange: () => ({ data: { subscription: { unsubscribe() {} } } }),
      getSession: async () => ({ data: { session: { user: USER } } }),
    },
    from: qb,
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
    Cloud: ctx.window.Cloud, calls, rejected, remote, store,
    init: (extra = {}) => ctx.window.Cloud.init({ rejected: (n, msg) => rejected.push([n, msg]), ...extra }),
    hold: () => { gate = []; },
    release: () => { const g = gate || []; gate = null; g.forEach(f => f()); },
    queue: () => JSON.parse(localStorage.getItem('typer.queue') || '[]'),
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
  const t = setup({ queue: [{ op: 'upsert', bet: bet('A') }, { op: 'upsert', bet: bet('B') }] });   // stara kolejka bez qid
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
  const t = setup({ queue: [{ op: 'upsert', bet: bet('A') }, { op: 'delete', id: 'X' }, { op: 'upsert', bet: bet('B') }] });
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
