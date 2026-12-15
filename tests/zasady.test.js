// Testy zasad grup i zgłoszeń (zasady.js, v2.9.25). Teksty muszą być DOSŁOWNIE jak w odpowiedzi prawnej P21.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const TZ = require('../zasady.js');

test('akceptacja zasad: okno tylko bez daty akceptacji', () => {
  assert.strictEqual(TZ.needsAcceptance(null), true);
  assert.strictEqual(TZ.needsAcceptance({}), true);
  assert.strictEqual(TZ.needsAcceptance({ nick: 'Ala', rules_accepted_at: null }), true);
  assert.strictEqual(TZ.needsAcceptance({ rules_accepted_at: '2026-12-15T17:00:00Z' }), false);
});

test('zasady: tytuł, 4 akapity i przyciski jak w P21 pkt 2', () => {
  assert.strictEqual(TZ.TITLE, 'Zasady grup i pseudonimów');
  assert.strictEqual(TZ.RULES.length, 4);
  assert.strictEqual(TZ.RULES[0], 'Nazwa grupy i Twój pseudonim są widoczne dla członków grupy.');
  assert.match(TZ.RULES[2], /^Treść niezgodną z zasadami możesz zgłosić przyciskiem „Zgłoś”\. Zgłoszenia sprawdzamy w ciągu 7 dni\.$/);
  assert.match(TZ.RULES[3], /napisz: typer49\.kontakt@gmail\.com\.$/);
  assert.strictEqual(TZ.ACCEPT, 'Akceptuję');
  assert.strictEqual(TZ.CANCEL, 'Anuluj');
});

test('zgłoś: przyciski i pytanie jak w P21 pkt 3', () => {
  assert.strictEqual(TZ.BTN_NICK, 'Zgłoś pseudonim');
  assert.strictEqual(TZ.BTN_GROUP, 'Zgłoś nazwę grupy');
  assert.strictEqual(TZ.BTN_REPORT, 'Zgłoś');
  assert.strictEqual(TZ.confirmText('Rodzinka'),
    'Zgłosić „Rodzinka” jako niezgodne z zasadami grup? Zgłoszony nie zobaczy, kto go zgłosił.');
});

test('zgłoś: komunikaty po wysłaniu, przy ponownym zgłoszeniu i bez internetu', () => {
  assert.deepStrictEqual(TZ.reportResult(null), { ok: true, text: 'Dziękujemy. Sprawdzimy zgłoszenie w ciągu 7 dni.' });
  const dup = { ok: true, text: 'To zgłoszenie już do nas trafiło.' };
  assert.deepStrictEqual(TZ.reportResult({ code: '23505', message: 'duplicate key value violates unique constraint "reports_once"' }), dup);
  assert.deepStrictEqual(TZ.reportResult({ message: 'duplicate key value violates unique constraint "reports_once"' }), dup);
  assert.strictEqual(TZ.reportResult({ message: 'TypeError: Failed to fetch' }).text, TZ.MSG_OFFLINE);
  assert.strictEqual(TZ.reportResult({ message: 'Za dużo zgłoszeń w ciągu doby. Spróbuj jutro.', code: 'P0001' }).ok, false);
  assert.strictEqual(TZ.reportResult({ code: '42501', message: 'new row violates row-level security policy' }).ok, false);
});

test('aplikacja: zasady przed pseudonimem, założeniem i dołączeniem do grupy; Zgłoś nie przy sobie', () => {
  const app = fs.readFileSync(path.join(__dirname, '..', 'app.js'), 'utf8');
  assert.match(app, /if \(nick\) \{ const r = await ensureRules\(\);/);
  assert.match(app, /const rr = await ensureRules\(\);[^\n]*\n[^\n]*\n\s+try \{ const gid = await Cloud\.createGroup/);
  assert.match(app, /async function tryJoin\(code\) \{\s+try \{\s+const r = await ensureRules\(\);/);
  assert.match(app, /if \(!ok\) \{ store\.set\(PENDING_JOIN, joinRaw\)/);
  assert.match(app, /m\.is_me \? '' : `<button class="link-btn" data-rnick/);
  const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
  assert.ok(html.indexOf('zasady.js') > 0 && html.indexOf('<script src="zasady.js"') < html.indexOf('<script src="app.js"'));
});
