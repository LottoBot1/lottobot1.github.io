/* Typer49 – wynik na karcie zakładu (UX-02, v2.9.26). Tylko prezentacja: rozliczenie (evalBet w app.js,
   bet_results w bazie) bez zmian.
   Zakład z Lotto Plus: dwa osobne, podpisane wiersze („Lotto”, „Lotto Plus”), trafienia liczone
   i opisane osobno dla każdej gry. Zakład bez Plusa – jeden wiersz jak dotąd.
   Logika bez DOM (testy: tests/karta.test.js). Plik działa w przeglądarce (window.TyperKarta) i w Node. */
(function (root) {
  'use strict';

  const O = root.TyperOdmiana || (typeof require === 'function' ? require('./odmiana.js') : null);

  /** „1 trafienie (11)”, „2 trafienia (3, 49)”, „0 trafień”. */
  function hitsText(hits) {
    const n = hits ? hits.length : 0;
    return O.count(n, 'trafienie', 'trafienia', 'trafień') + (n ? ` (${hits.join(', ')})` : '');
  }

  /**
   * Wiersze wyniku rozliczonego zakładu. b = zakład ({ plus }), e = wynik evalBet ({ status, hl, hp, plusMissing }).
   * Zwraca [] dla zakładu nierozliczonego; inaczej [{ game, label, hits, text }] – hits = trafione liczby
   * (null = brak wyników tej gry).
   */
  function rows(b, e) {
    if (!e || e.status !== 'done') return [];
    const out = [{ game: 'lotto', label: 'Lotto', hits: e.hl || [], text: hitsText(e.hl || []) }];
    if (b && b.plus) {
      out.push(e.hp
        ? { game: 'lottoplus', label: 'Lotto Plus', hits: e.hp, text: hitsText(e.hp) }
        : { game: 'lottoplus', label: 'Lotto Plus', hits: null, text: 'brak wyników' });
    }
    return out;
  }

  const api = { hitsText, rows };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperKarta = api;
})(typeof window !== 'undefined' ? window : globalThis);
