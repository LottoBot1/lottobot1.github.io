// Testy Content-Security-Policy (v2.9.31): polityka w index.html i privacy.html oraz to, że aplikacja jej nie łamie.
// Zasada (CLAUDE.md, „CSP”): nowy adres z sieci = zmiana polityki, tego testu i zgoda właściciela.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ROOT = path.join(__dirname, '..');
const read = f => fs.readFileSync(path.join(ROOT, f), 'utf8');
const APP = 'https://ydntwczvpzydwqqwhmof.supabase.co';
const CDN = /const CDN = '([^']+)'/.exec(read('sw.js'))[1];

function policy(file) {
  const m = [...read(file).matchAll(/<meta http-equiv="Content-Security-Policy" content="([^"]+)">/g)];
  assert.equal(m.length, 1, file);
  return Object.fromEntries(m[0][1].split(';').map(d => { const [k, ...v] = d.trim().split(/\s+/); return [k, v]; }));
}

test('index.html: dokładna polityka – z sieci tylko biblioteka Supabase i nasza baza', () => {
  assert.deepEqual(policy('index.html'), {
    'default-src': ["'self'"], 'script-src': ["'self'", CDN], 'worker-src': ["'self'"],
    'connect-src': ["'self'", APP, APP.replace('https:', 'wss:')], 'img-src': ["'self'", 'data:'], 'style-src': ["'self'"],
    'object-src': ["'none'"], 'base-uri': ["'self'"], 'form-action': ["'self'"],
  });
  assert.ok(read('config.js').includes(`supabaseUrl: '${APP}'`));
});

test('privacy.html: bez żadnego adresu z sieci', () => {
  const p = policy('privacy.html');
  assert.deepEqual(p['script-src'], ["'self'"]);
  assert.deepEqual(p['style-src'], ["'self'"]);
  for (const v of Object.values(p).flat()) assert.ok(["'self'", "'none'", 'data:'].includes(v), v);
});

test('polityka stoi przed pierwszym skryptem i stylem', () => {
  for (const f of ['index.html', 'privacy.html']) {
    const h = read(f), at = h.indexOf('http-equiv="Content-Security-Policy"');
    for (const tag of ['<script', '<link', '<style']) { const i = h.indexOf(tag); assert.ok(i < 0 || i > at, `${f}: ${tag}`); }
  }
});

test('brak skryptów, stylów i zdarzeń wpisanych w stronę', () => {
  const html = ['index.html', 'privacy.html'], js = fs.readdirSync(ROOT).filter(f => f.endsWith('.js'));
  for (const f of html) {
    assert.doesNotMatch(read(f), /<style|<script(?![^>]*\ssrc=)/i, f);
  }
  for (const f of [...html, ...js]) {
    const s = read(f).replace(/^\s*(\/\/|\*|\/\*).*$/gm, '');
    assert.doesNotMatch(s, /\sstyle="(?!…)/, f);
    assert.doesNotMatch(s, /<[^>]*\son(click|error|load|input|change|submit|focus|blur)\s*=/i, f);
    assert.doesNotMatch(s, /javascript:|\beval\(|new Function\(|\.setAttribute\(\s*['"]style/, f);
  }
});

test('adres biblioteki taki sam w index.html, CSP i sw.js; wiek.js w <head> i w pamięci offline', () => {
  const h = read('index.html');
  const ext = [...h.matchAll(/<(?:script|link|img)[^>]*(?:src|href)="(https?:[^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(ext, [CDN]);
  assert.ok(h.indexOf('<script src="wiek.js"></script>') < h.indexOf('</head>') && h.includes('<script src="wiek.js"></script>'));
  assert.match(read('sw.js'), /SHELL = \[[^\]]*'wiek\.js'/);
});

test('skrypty w <body> mają defer (CSP w <meta> wyłącza pobieranie z wyprzedzeniem – bez defer wczytują się po kolei)', () => {
  const h = read('index.html'), tags = [...h.slice(h.indexOf('<body')).matchAll(/<script\b[^>]*>/g)].map(m => m[0]);
  assert.ok(tags.length > 10 && tags[tags.length - 1].includes('src="app.js"'));
  for (const t of tags) assert.match(t, /^<script defer src="/, t);
});

test('wiek.js: ekran 18+ ukryty tylko przy poprawnym zapisie', () => {
  const vm = require('node:vm');
  const run = value => {
    const cls = [];
    const ctx = { JSON, document: { documentElement: { classList: { add: c => cls.push(c) } } },
      localStorage: { getItem: () => { if (value === 'BŁĄD') throw new Error('brak dostępu'); return value; } } };
    vm.runInNewContext(read('wiek.js'), ctx);
    return cls;
  };
  assert.deepEqual(run('{"v":1,"at":"2026-12-01T10:00:00Z"}'), ['adult-ok']);
  for (const v of [null, '{}', '{"v":2}', 'zepsute', 'BŁĄD']) assert.deepEqual(run(v), []);
});
