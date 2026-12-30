/* Typer49 – „Co nowego”: jedyne źródło listy zmian widocznych dla użytkownika + reguła jednorazowego okienka.
   PRZY KAŻDEJ NOWEJ WERSJI widocznej dla użytkownika dopisz wpis NA GÓRZE listy: numer (jak w sw.js), data,
   1–4 krótkie punkty prostym językiem. Bez nazw technicznych, obietnic wygranych, zapowiedzi i zmian niewidocznych
   (automaty, testy). Wersja bez wpisu = bez okienka. Numerów i tekstów pilnuje tests/zmiany.test.js.
   Plik działa w przeglądarce (window.TyperZmiany) i w Node. */
(function (root) {
  'use strict';

  const LIST = [
    { v: '2.9.31', date: '2026-12-30', items: [
      'Bezpieczniejsze grupy: dłuższe kody w nowych grupach i limit nieudanych prób. Obecne kody działają dalej.',
      'Lepiej zabezpieczona strona aplikacji.',
      'Animacja nowych wyników pokazuje się raz na losowanie.',
      'Zaktualizowana polityka prywatności.',
    ] },
    { v: '2.9.30', date: '2026-12-30', items: [
      'Zakłady zapisane bez internetu trafiają zawsze na właściwe konto, także na wspólnym urządzeniu.',
      'Zaktualizowana polityka prywatności.',
    ] },
    { v: '2.9.29', date: '2026-12-30', items: [
      'Dokładniejszy zegar i odliczanie do losowania.',
      'Wygodniejszy ekran Start na komputerze.',
      'W zakładce Zakłady widać, na jakim koncie jesteś.',
    ] },
    { v: '2.9.28', date: '2026-12-21', items: [
      'Nowy ekran Start: licznik do losowania, ostatnie wyniki i skróty w jednym miejscu.',
    ] },
    { v: '2.9.27', date: '2026-12-18', items: [
      'Zaktualizowana polityka prywatności. Nieużywane od 90 dni sesje logowania są usuwane automatycznie.',
    ] },
    { v: '2.9.26', date: '2026-12-16', items: [
      'Przycisk Wstecz wraca do poprzedniego ekranu.',
      'Wyniki zakładów z Lotto Plus w osobnym wierszu.',
      'Czytelniejsze kolory.',
      'Zasady grup przy uruchomieniu dla osób, które ich jeszcze nie zaakceptowały.',
    ] },
    { v: '2.9.25', date: '2026-12-15', items: [
      'Zasady grup i pseudonimów. Niedozwolone treści w grupach możesz teraz zgłosić przyciskiem Zgłoś.',
    ] },
    { v: '2.9.24', date: '2026-12-13', items: [
      'Generator nazywa się teraz Zestawy, a wszystkie metody wyboru liczb są widoczne od razu.',
      'Metoda „Statystyka” to teraz „Według częstości” – z wyjaśnieniem, że nie zwiększa szans.',
    ] },
    { v: '2.9.23', date: '2026-12-11', items: [
      'Drobne poprawki tekstów.',
    ] },
    { v: '2.9.22', date: '2026-12-09', items: [
      'Polityka prywatności: jak usunąć konto bez aplikacji.',
    ] },
    { v: '2.9.20', date: '2026-12-09', items: [
      'Import kopii pomija błędne zakłady i mówi, ile ich było.',
      'Zakład, którego nie udało się zapisać na koncie, zostaje na urządzeniu z oznaczeniem ⚠️.',
      'Większe przyciski i lepsza obsługa czytników ekranu.',
    ] },
    { v: '2.9.19', date: '2026-12-06', items: [
      'Czytelniejsze kolory linków w jasnym motywie i większe przyciski.',
      'Poprawki zapisu zakładów bez internetu.',
    ] },
    { v: '2.9.18', date: '2026-12-06', items: [
      'Nowy adres aplikacji: typer49.pl.',
      'Zaloguj się ponownie, a na telefonie zainstaluj aplikację z nowego adresu i włącz powiadomienia.',
    ] },
    { v: '2.9.17', date: '2026-12-06', items: [
      'Wyniki grupy liczą się od losowań po Twoim dołączeniu do grupy.',
      'Poprawiona odmiana słów przy liczbach (np. „2 zakłady”, „5 trafień”).',
      'Zmiana hasła może wymagać kodu wysłanego na Twój e-mail. Hasło ma co najmniej 8 znaków.',
      'Zaktualizowana polityka prywatności (link w zakładce Więcej).',
    ] },
    { v: '2.9.16', date: '2026-12-04', items: [
      'Zaktualizowana polityka prywatności (link w zakładce Więcej).',
      'Udostępniane zestawy mają nowy tytuł: „Moje liczby – Typer49”.',
    ] },
    { v: '2.9.15', date: '2026-12-02', items: [
      'Ranking wszystkich graczy jest wyłączony. Grupy ze znajomymi działają jak dotąd – mają teraz własną zakładkę „Grupy”.',
      'Podpowiedź przy własnych liczbach mówi teraz o przycisku „Zapisz zakład”.',
    ] },
    { v: '2.9.14', date: '2026-11-29', items: [
      'Polityka prywatności: nowy punkt dla osób biorących udział w teście aplikacji w Google Play.',
    ] },
    { v: '2.9.13', date: '2026-11-27', items: [
      'Poprawka: po aktualizacji aplikacja od razu wczytuje wszystkie nowe pliki.',
    ] },
    { v: '2.9.12', date: '2026-11-25', items: [
      'Nowa sekcja „Co nowego” w zakładce Więcej i link „Napisz do nas”.',
    ] },
    { v: '2.9.11', date: '2026-11-25', items: [
      'Nowa, pełniejsza polityka prywatności (link w zakładce Więcej).',
    ] },
    { v: '2.9.10', date: '2026-11-23', items: [
      'Podgląd hasła: ikona oka przy logowaniu, zakładaniu konta i ustawianiu nowego hasła.',
      'Telefon łatwiej zapisze nowe hasło do właściwego konta.',
    ] },
    { v: '2.9.9', date: '2026-11-22', items: [
      'Poprawka: zasady prywatności można znowu przewinąć do końca.',
    ] },
    { v: '2.9.8', date: '2026-11-22', items: [
      'Ranking: zwykłe numery miejsc i czytelniejszy opis „najwięcej trafień”.',
      'Pod rankingiem i w grupach przypominamy, że wyniki są losowe.',
    ] },
    { v: '2.9.7', date: '2026-11-22', items: [
      'Potwierdzenie ukończenia 18 lat przy pierwszym uruchomieniu.',
      'W zakładce Więcej: link do pomocy w problemach z hazardem i link do źródła wyników.',
    ] },
    { v: '2.9.6', date: '2026-11-22', items: [
      'Czytelniejsze nazwy w Generatorze i Statystykach, np. „najczęstsze”, „najrzadsze” i „przerwa”.',
      'Nowa sekcja „O aplikacji i odpowiedzialna gra” w zakładce Więcej.',
    ] },
    { v: '2.9.5', date: '2026-11-22', items: [
      'Pasek „Dostępna nowa wersja – Odśwież”, gdy aplikacja była długo otwarta.',
      'Po odświeżeniu zostają wybrane liczby, wygenerowane zestawy i wpisany kupon.',
    ] },
  ];

  const SEEN_KEY = 'typer.seenVersion';   // ostatnia wersja, dla której pokazano „Co nowego” na tym urządzeniu

  function parse(v) {
    const m = /^(\d+)\.(\d+)\.(\d+)$/.exec(String(v == null ? '' : v));
    return m ? [+m[1], +m[2], +m[3]] : null;
  }
  /** Porównanie wersji jako liczb (2.9.10 > 2.9.9): >0, 0, <0 albo null przy złym formacie. */
  function compare(a, b) {
    const x = parse(a), y = parse(b);
    if (!x || !y) return null;
    for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] - y[i];
    return 0;
  }

  /** Najnowszy wpis wczytanej listy = wersja, na której działa ta strona (lista jest częścią jej kodu). */
  const current = () => LIST[0] || null;

  /** Co zrobić przy starcie: 'show' – pokaż okienko, 'store' – tylko zapamiętaj wersję (nowy użytkownik), 'none'.
      Cofnięcie do starszej wersji nie pokazuje okienka. existing = dane aplikacji były tu przed tym startem. */
  function decide({ seen, current: cur, existing }) {
    if (!parse(cur)) return 'none';
    if (parse(seen)) return compare(cur, seen) > 0 ? 'show' : 'none';
    return existing ? 'show' : 'store';
  }

  /** Czy ktoś już korzystał z aplikacji na tym urządzeniu (są jej dane w localStorage). */
  function hasAppData(keys) {
    return keys.some(k => /^(lotto2|typer)\./.test(k) && k !== SEEN_KEY);
  }

  /** Stan urządzenia: {seen, existing} albo null, gdy localStorage jest niedostępne. */
  function readState(storage) {
    try {
      const keys = [];
      for (let i = 0; i < storage.length; i++) keys.push(storage.key(i));
      return { seen: storage.getItem(SEEN_KEY), existing: hasAppData(keys) };
    } catch { return null; }
  }

  /** Zapamiętuje wersję; false, gdy się nie da (wtedy okienka nie pokazujemy – wracałoby przy każdym starcie). */
  function markSeen(storage, v) {
    try { storage.setItem(SEEN_KEY, v); return true; } catch { return false; }
  }

  // Stan sprzed startu app.js, który sam zapisuje dane – inaczej nowy użytkownik wyglądałby na dotychczasowego.
  let initial = null;
  if (typeof window !== 'undefined') { try { initial = readState(window.localStorage); } catch { initial = null; } }

  const api = { LIST, SEEN_KEY, compare, current, decide, hasAppData, readState, markSeen, initial };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperZmiany = api;
})(typeof window !== 'undefined' ? window : globalThis);
