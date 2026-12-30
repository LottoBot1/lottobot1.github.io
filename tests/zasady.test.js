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
  assert.ok(html.indexOf('zasady.js') > 0 && html.indexOf('<script defer src="zasady.js"') < html.indexOf('<script defer src="app.js"'));
});

test('P22 pkt 3 (v2.9.26): decyzja administratora – „poinformujemy Cię w aplikacji lub e-mailem”', () => {
  assert.strictEqual(TZ.RULES[3],
    'Administrator może zmienić lub usunąć pseudonim albo nazwę grupy, usunąć grupę lub zablokować konto, które łamie zasady. O takiej decyzji poinformujemy Cię w aplikacji lub e-mailem. Jeśli się z nią nie zgadzasz, napisz: typer49.kontakt@gmail.com.');
  assert.ok(!TZ.RULES.join(' ').includes('poinformujemy w aplikacji.'));
  // ten sam tekst w oknie i w Więcej → O aplikacji → Zasady grup (jedno źródło: TZ.RULES przez rulesHtml)
  const app = fs.readFileSync(path.join(__dirname, '..', 'app.js'), 'utf8');
  assert.match(app, /const rulesHtml = \(\) => TGR\.RULES\.map/);
  assert.match(app, /\$\('#rulesText'\); if \(rt\) rt\.innerHTML = rulesHtml\(\);/);
  assert.match(app, /askConfirm\(TGR\.TITLE, rulesHtml\(\), TGR\.ACCEPT\)/);
});

test('4a: okno przy uruchomieniu – konto w grupie bez akceptacji: tak; po akceptacji: nie', () => {
  assert.strictEqual(TZ.startupPrompt({ profile: { nick: null, rules_accepted_at: null }, groups: 1, online: true }), true);
  assert.strictEqual(TZ.startupPrompt({ profile: { nick: 'Ala', rules_accepted_at: null }, groups: 0, online: true }), true);
  assert.strictEqual(TZ.startupPrompt({ profile: { nick: 'Ala', rules_accepted_at: '2026-12-16T10:00:00Z' }, groups: 2, online: true }), false);
});

test('4a: bez pseudonimu i grup – bez okna; offline – bez okna; profil niewczytany – bez okna', () => {
  assert.strictEqual(TZ.startupPrompt({ profile: { nick: null, rules_accepted_at: null }, groups: 0, online: true }), false);
  assert.strictEqual(TZ.startupPrompt({ profile: { nick: '   ', rules_accepted_at: null }, groups: 0, online: true }), false);
  assert.strictEqual(TZ.startupPrompt({ profile: { nick: 'Ala', rules_accepted_at: null }, groups: 1, online: false }), false);
  assert.strictEqual(TZ.startupPrompt({ profile: null, groups: 1, online: true }), false);
});

test('4a: aplikacja – raz na uruchomienie, po 18+ i „Co nowego”, Anuluj nic nie zapisuje', () => {
  const app = fs.readFileSync(path.join(__dirname, '..', 'app.js'), 'utf8');
  const fn = /function startupRules\(\) \{[\s\S]*?\n  \}/.exec(app)[0];
  assert.match(fn, /rulesRun\.done === u\.id/);                       // najwyżej raz na uruchomienie (na konto)
  assert.match(fn, /adult-ok/);                                       // po ekranie 18+
  assert.match(fn, /#newsModal'\)\.hidden/);                          // nie razem z „Co nowego”
  assert.match(fn, /TGR\.startupPrompt\(\{ profile: acct\.profile, groups: rk\.groups\.length, online: navigator\.onLine \}\)/);
  assert.match(fn, /rulesRun\.done = u\.id;\s+ensureRules\(\)/);       // „Akceptuję” → accept_group_rules jak w v2.9.25
  // Anuluj: ensureRules zwraca false bez wywołania Cloud.acceptRules – zmiana pseudonimu i grupy nadal wymaga akceptacji
  assert.match(app, /if \(!\(await askConfirm\(TGR\.TITLE, rulesHtml\(\), TGR\.ACCEPT\)\)\) return false;\s+try \{\s+const t = await Cloud\.acceptRules\(\);/);
  assert.match(app, /if \(join\) rulesRun\.done = user\.id;/);         // zaproszenie z linku pyta samo – bez drugiego okna
  assert.match(app, /closeNews[\s\S]*?setTimeout\(startupRules, 0\)/);
});
