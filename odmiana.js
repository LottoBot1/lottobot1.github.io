/* Typer49 – polska odmiana rzeczowników po liczebnikach (T1, v2.9.17).
   Jedyna funkcja pomocnicza w aplikacji: plural(n, '1 …', '2–4 …', '5 …'), np.
     plural(1, 'zakład', 'zakłady', 'zakładów') → 'zakład'
     plural(22, 'zakład', 'zakłady', 'zakładów') → 'zakłady'
     plural(12, 'zakład', 'zakłady', 'zakładów') → 'zakładów'
   count(n, …) dokleja liczbę: '5 zakładów'. Testy: tests/odmiana.test.js.
   Plik działa w przeglądarce (window.TyperOdmiana) i w Node. */
(function (root) {
  'use strict';

  /** Forma po liczbie n: one – dokładnie 1; few – końcówka 2–4 (bez 12–14); many – reszta (0, 5–21, 25…). */
  function plural(n, one, few, many) {
    const a = Math.abs(Math.trunc(Number(n) || 0));
    if (a === 1) return one;
    const d = a % 10, dd = a % 100;
    return d >= 2 && d <= 4 && (dd < 12 || dd > 14) ? few : many;
  }

  /** Liczba ze słowem: count(3, 'trafienie', 'trafienia', 'trafień') → '3 trafienia'. */
  const count = (n, one, few, many) => `${n} ${plural(n, one, few, many)}`;

  const api = { plural, count };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperOdmiana = api;
})(typeof window !== 'undefined' ? window : globalThis);
