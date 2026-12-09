/* Typer49 – sprawdzanie zakładów z plików i z pamięci urządzenia (Q1-02, v2.9.20).
   Zakład jest poprawny, gdy ma: datę, którą da się odczytać (lata 1957–2100), 6 RÓŻNYCH liczb całkowitych 1–49
   i identyfikator 4–40 znaków (tak samo jak wymaga baza: bets_id_check, bets_nums_valid).
   - cleanImported(raw, newId) – zakład z pliku → poprawny obiekt albo null (pominięty),
   - importList(list, newId, parsePrize) – lista z pliku → { bets, skipped },
   - isValidStored(b)          – zapisany na urządzeniu zakład nadaje się do wyświetlenia (data, liczby),
   - splitStored(list)         – { ok, bad }: złe wpisy nie psują ekranu i nie są kasowane (osobny klucz).
   Plik działa w przeglądarce (window.TyperZaklady) i w Node. Testy: tests/zaklady.test.js. */
(function (root) {
  'use strict';

  const MIN_YEAR = 1957, MAX_YEAR = 2100;

  /** Data zakładu → ISO albo null, gdy nie da się jej odczytać. */
  function cleanTime(t) {
    if (typeof t !== 'string' && typeof t !== 'number') return null;
    const d = new Date(t);
    const ms = d.getTime();
    if (!Number.isFinite(ms)) return null;
    const y = d.getUTCFullYear();
    if (y < MIN_YEAR || y > MAX_YEAR) return null;
    return d.toISOString();
  }

  /** Liczby zakładu → posortowane 6 różnych liczb 1–49 albo null. Przyjmuje liczby i napisy z samymi cyframi. */
  function cleanNums(nums) {
    if (!Array.isArray(nums) || nums.length !== 6) return null;
    const out = [];
    for (const x of nums) {
      if (typeof x === 'string' && !/^\s*\d{1,2}\s*$/.test(x)) return null;
      if (typeof x !== 'string' && typeof x !== 'number') return null;
      const n = Number(x);
      if (!Number.isInteger(n) || n < 1 || n > 49) return null;
      out.push(n);
    }
    if (new Set(out).size !== 6) return null;
    return out.sort((a, b) => a - b);
  }

  const validId = id => typeof id === 'string' && id.length >= 4 && id.length <= 40;

  /** Zakład z pliku (JSON z kopii albo wiersz starego CSV) → zakład aplikacji albo null.
      parsePrize (bilans.js) – opcjonalnie: kwota wygranej z pliku; zła kwota jest pomijana, zakład zostaje. */
  function cleanImported(raw, newId, parsePrize) {
    if (!raw || typeof raw !== 'object') return null;
    const t = cleanTime(raw.t), nums = cleanNums(raw.nums);
    if (!t || !nums) return null;
    const id = raw.id == null || raw.id === '' ? newId() : raw.id;
    if (!validId(id)) return null;
    const bet = {
      id, t, nums,
      method: String(raw.method || 'import').slice(0, 20),
      base: raw.base === 'lottoplus' ? 'lottoplus' : 'lotto',
      plus: !!raw.plus,
      played: !!raw.played,
    };
    if (parsePrize && raw.prize != null) {
      const p = parsePrize(raw.prize);
      if (typeof p === 'number' && Number.isFinite(p)) bet.prize = p;
    }
    return bet;
  }

  function importList(list, newId, parsePrize) {
    const bets = [];
    let skipped = 0;
    for (const raw of Array.isArray(list) ? list : []) {
      const b = cleanImported(raw, newId, parsePrize);
      if (b) bets.push(b); else skipped++;
    }
    return { bets, skipped };
  }

  /** Zakład z pamięci urządzenia nadaje się do wyświetlenia (data i liczby; id – dowolny niepusty napis).
      Długości id nie sprawdzamy: starsze wersje przyjmowały z importu dowolne id, a ekran od tego się nie psuje. */
  const isValidStored = b => !!b && typeof b === 'object' && typeof b.id === 'string' && b.id !== ''
    && !!cleanTime(b.t) && !!cleanNums(b.nums);

  function splitStored(list) {
    const ok = [], bad = [];
    for (const b of Array.isArray(list) ? list : []) (isValidStored(b) ? ok : bad).push(b);
    return { ok, bad };
  }

  const api = { cleanTime, cleanNums, cleanImported, importList, isValidStored, splitStored };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperZaklady = api;
})(typeof window !== 'undefined' ? window : globalThis);
