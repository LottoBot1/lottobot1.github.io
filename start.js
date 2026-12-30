/* Typer49 – ekran Start v2 (K26, v2.9.28): wybór stanu karty głównej i teksty. Sama prezentacja –
   rozliczanie zakładów (evalBet w app.js, bet_results w bazie) bez zmian.
   Stany karty głównej:
     'offline' – brak internetu: żółty pasek, licznik działa lokalnie, ostatnie zapisane wyniki;
     'after'   – są pobrane wyniki losowania i od losowania (22:00 czasu polskiego) nie minęły 24 h;
     'before'  – licznik do następnego losowania i ostatnie wyniki.
   Zasady tekstów (P9): bez kwot, bez słowa „wygrana” i bez obietnic.
   Logika bez DOM (testy: tests/start.test.js). Plik działa w przeglądarce (window.TyperStart) i w Node. */
(function (root) {
  'use strict';

  const inNode = typeof require === 'function';
  const T = root.TyperTime || (inNode ? require('./time.js') : null);
  const O = root.TyperOdmiana || (inNode ? require('./odmiana.js') : null);

  const FRESH_MS = 24 * 3600000;      // jak długo po losowaniu Start pokazuje „Wyniki losowania”
  const SEEN_DRAW_KEY = 'typer.seenDraw';   // sam numer losowania (bez daty i konta); nie jest nigdzie wysyłany
  const pad = n => String(n).padStart(2, '0');

  /** latest = ostatnie losowanie Lotto z danych ({date, manual}) albo null. Wynik wpisany ręcznie to nie „NOWE”. */
  function cardState({ now, online, latest }) {
    if (online === false) return 'offline';
    if (latest && !latest.manual) {
      const age = +now - +T.drawInstant(latest.date);
      if (age >= 0 && age < FRESH_MS) return 'after';
    }
    return 'before';
  }

  /** Czy pokazać animację nowych wyników: raz na losowanie na tym urządzeniu (seen = zapamiętany numer albo null). */
  const animDue = (no, seen) => Number.isInteger(no) && no !== seen;

  /** Składniki licznika; po terminie same zera. */
  function countdown(target, now) {
    const s = Math.max(0, Math.floor((+target - +now) / 1000));
    const d = Math.floor(s / 86400);
    return { d, h: Math.floor(s / 3600) % 24, m: Math.floor(s / 60) % 60, s: s % 60, dayWord: O.plural(d, 'dzień', 'dni', 'dni') };
  }

  /** Chip po losowaniu: tylko z kontem i tylko, gdy są zakłady rozliczone z tym losowaniem; inaczej null. */
  function chipText({ account, settled, best }) {
    if (!account || !(settled > 0)) return null;
    return `Twoje zakłady rozliczone: ${settled} · najwięcej trafień: ${best || 0}`;
  }

  /** Trzy kafelki „Twoje zakłady”: [liczba, podpis]. Bez rozliczonych zakładów trafienia to „–”, nie 0. */
  function tiles({ pending, settled, best }) {
    return [
      [String(pending), O.plural(pending, 'oczekuje', 'oczekują', 'oczekuje')],
      [String(settled), O.plural(settled, 'rozliczony', 'rozliczone', 'rozliczonych')],
      [settled > 0 ? String(best || 0) : '–', 'najwięcej trafień'],
    ];
  }

  /** Żółty pasek; updated = czas pobrania wyników (ISO) albo brak danych na urządzeniu. */
  function offlineText(updated) {
    const t = updated ? new Date(updated) : null;
    if (!t || Number.isNaN(+t)) return 'Brak internetu. Wyniki pojawią się automatycznie po połączeniu.';
    const p = T.parts(t);
    return `Brak internetu. Pokazuję ostatnie zapisane wyniki (pobrane ${pad(p.d)}.${pad(p.m)}, ${pad(p.h)}:${pad(p.mi)} czasu polskiego). Odświeżę automatycznie po połączeniu.`;
  }

  const api = { FRESH_MS, SEEN_DRAW_KEY, cardState, animDue, countdown, chipText, tiles, offlineText };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperStart = api;
})(typeof window !== 'undefined' ? window : globalThis);
