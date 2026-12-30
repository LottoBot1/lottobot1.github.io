// Testy kodów grup i limitu prób dołączenia (v2.9.31): odpowiedzi join_group w aplikacji oraz zgodność plików SQL.
// Samą bazę sprawdza cofany test supabase/kody_grup_v2_9_31_test.sql.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const TD = require('../dostep.js');
const read = f => fs.readFileSync(path.join(__dirname, '..', f), 'utf8').replace(/\r\n/g, '\n');

// cloud.js z atrapą Supabase, w której join_group odpowiada tak, jak podano.
async function cloud(answer) {
  const user = { id: '00000000-0000-4000-8000-0000000000a1' }, args = [];
  const ctx = {
    console: { warn() {}, log() {}, error() {} }, localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    navigator: { onLine: true }, setTimeout, clearTimeout, Promise, Date, Math, JSON, Set, Map, addEventListener() {},
  };
  ctx.window = ctx;
  ctx.APP_CONFIG = { supabaseUrl: 'https://x.invalid', supabaseKey: 'k' };
  ctx.supabase = { createClient: () => ({
    auth: { onAuthStateChange() {}, getSession: async () => ({ data: { session: { user } } }) },
    rpc: async (name, a) => { args.push([name, a.p_code]); return answer; },
  }) };
  vm.runInNewContext(read('cloud.js'), ctx);
  await ctx.Cloud.init({});
  return { join: ctx.Cloud.joinGroup, args };
}
const GID = '11111111-2222-4333-8444-555555555555';

test('dołączenie: baza zwraca id grupy jako tekst', async () => {
  const c = await cloud({ data: GID, error: null });
  assert.equal(await c.join('ABCDEFGHJKLM'), GID);
  assert.deepEqual(c.args, [['join_group', 'ABCDEFGHJKLM']]);
});

test('zły kod i blokada: komunikat z bazy bez zmian', async () => {
  for (const message of ['Nie ma grupy o takim kodzie.',
    'Nie ma grupy o takim kodzie. Za dużo nieudanych prób. Spróbuj ponownie za 60 min.',
    'Za dużo nieudanych prób dołączenia do grupy. Spróbuj ponownie za 7 min.']) {
    const c = await cloud({ data: null, error: { code: 'P0001', message, details: null, hint: null } });
    await assert.rejects(c.join('ZZZZZZZZ'), e => e.message === message);
  }
});

test('odpowiedź inna niż id grupy nigdy nie wygląda jak dołączenie', async () => {
  const c = await cloud({ data: { code: 'P0001', message: 'Nie ma grupy o takim kodzie.' }, error: null });
  await assert.rejects(c.join('ZZZZZZZZ'), e => e.message === 'Nie ma grupy o takim kodzie.');
  await assert.rejects((await cloud({ data: null, error: null })).join('ZZZZZZZZ'));
});

test('kody 8- i 12-znakowe mieszczą się w polu, linku i zaproszeniu czekającym na logowanie', () => {
  assert.match(read('index.html'), /name="code" maxlength="12"/);
  assert.ok(read('app.js').includes('/^#join=([A-Za-z0-9]{4,12})$/'));
  const now = Date.parse('2026-12-30T12:00:00Z'), at = '2026-12-30T11:00:00Z';
  for (const code of ['0A1B2C3D', '23456789ABCD', 'NPQRSTUVWXYZ']) assert.equal(TD.pendingJoin({ code, at }, now), code);
});

test('SQL: test zawiera dokładną treść migracji; kody z 32 znaków bez 0, 1, I, O', () => {
  const sql = read('supabase/kody_grup_v2_9_31.sql'), t = read('supabase/kody_grup_v2_9_31_test.sql');
  const inTest = t.slice(t.indexOf('-- >>> MIGRACJA\n') + '-- >>> MIGRACJA\n'.length, t.indexOf('-- <<< MIGRACJA'));
  assert.equal(inTest, sql);
  assert.match(t, /\nbegin;\n/);
  assert.match(t, /raise exception 'WYNIK_TESTU %'[\s\S]*\nrollback;\n$/);
  const abc = /substr\('([0-9A-Z]+)'/.exec(sql)[1];
  assert.equal(abc.length, 32);
  assert.equal(new Set(abc).size, 32);
  assert.doesNotMatch(abc, /[01IO]/);
});

test('SQL: kolumny profilu dostępne dla aplikacji = kolumny czytane w cloud.js; licznika wśród nich nie ma', () => {
  const grant = /grant select \(([^)]+)\) on public\.profiles/.exec(read('supabase/kody_grup_v2_9_31.sql'))[1].split(/,\s*/);
  const used = /from\('profiles'\)\.select\('([^']+)'\)/.exec(read('cloud.js'))[1].split(/,\s*/);
  for (const c of [...used, 'id']) assert.ok(grant.includes(c), c);
  assert.ok(!grant.some(c => c.startsWith('join_')));
});
