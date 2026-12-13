// Nazwy generatora widoczne dla użytkownika wg odpowiedzi prawnej P17 (v2.9.24) i UX-04.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const read = f => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const html = read('index.html'), app = read('app.js'), css = read('app.css');
const KOMUNIKAT = 'Liczby dobierane według tego, jak często padały w przeszłości. To tylko inny sposób wyboru – nie zwiększa szans. Każda kombinacja ma takie samo prawdopodobieństwo wylosowania.';

test('zakładka „Zestawy”, nagłówek „Generator zestawów liczb”, przycisk „Losuj zestawy”', () => {
  assert.match(html, /data-view="gen">[\s\S]*?<span>Zestawy<\/span>/);
  assert.match(html, /<h2>Generator zestawów liczb<\/h2>/);
  assert.match(html, /id="genBtn">Losuj zestawy</);
  assert.doesNotMatch(html + app, /Generator zakładów|zakładce Generator|<span>Generator<\/span>/);
});

test('metody: „Losowo” pierwsza i domyślna, „Według częstości” bez wyróżnienia', () => {
  const chips = [...html.match(/<div class="chips" id="methodChips">([\s\S]*?)<\/div>/)[1].matchAll(/<button class="([^"]*)" data-method="(\w+)"[^>]*>([^<]*)</g)];
  assert.deepStrictEqual(chips.map(m => m[2]), ['random', 'stat', 'trend', 'manual', 'system']);
  assert.ok(chips[0][1].includes('active'), 'Losowo aktywna na starcie');
  assert.ok(chips.slice(1).every(m => !m[1].includes('active')));
  assert.strictEqual(chips[1][3].trim(), '📊 Według częstości');
  assert.match(app, /method: 'random',/);
  assert.match(app, /stat: 'Według częstości'/);
  assert.doesNotMatch(html.match(/id="methodChips">[\s\S]*?<\/div>/)[0], /Statystyka|gorąc|najlepsz|polecan/i);
});

test('stały komunikat przy „Według częstości” (dokładny tekst P17)', () => {
  assert.ok(app.includes(`stat: '${KOMUNIKAT}'`));
});

test('UX-04: przyciski metod zawijają się zamiast przewijania w bok', () => {
  assert.match(css, /#methodChips\s*\{[^}]*flex-wrap:\s*wrap/);
  assert.match(css, /\.chip\s*\{[^}]*min-height:\s*44px/);
});
