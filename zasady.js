/* Typer49 – zasady grup i pseudonimów oraz zgłoszenia treści (v2.9.25; zasady Google Play o treściach
   użytkowników – UGC; teksty DOSŁOWNIE z odpowiedzi prawnej P21 pkt 2 i 3, zdanie o decyzji wg P22 pkt 3
   (v2.9.26) – nie zmieniać bez prawnika).
   Logika bez DOM: needsAcceptance (czy pokazać okno zasad), reportResult (komunikat po zgłoszeniu),
   confirmText (pytanie przed zgłoszeniem). Testy: tests/zasady.test.js.
   Plik działa w przeglądarce (window.TyperZasady) i w Node. */
(function (root) {
  'use strict';

  const TITLE = 'Zasady grup i pseudonimów';
  /** Akapity zasad (P21 pkt 2) – zwykły tekst, bez HTML. */
  const RULES = [
    'Nazwa grupy i Twój pseudonim są widoczne dla członków grupy.',
    'Zabronione są nazwy i pseudonimy obraźliwe, wulgarne, nienawistne, o treści seksualnej, zachęcające do przemocy lub hazardu, podszywanie się pod inne osoby oraz podawanie danych osobowych innych osób (np. nazwiska, telefonu, adresu).',
    'Treść niezgodną z zasadami możesz zgłosić przyciskiem „Zgłoś”. Zgłoszenia sprawdzamy w ciągu 7 dni.',
    'Administrator może zmienić lub usunąć pseudonim albo nazwę grupy, usunąć grupę lub zablokować konto, które łamie zasady. O takiej decyzji poinformujemy Cię w aplikacji lub e-mailem. Jeśli się z nią nie zgadzasz, napisz: typer49.kontakt@gmail.com.',
  ];
  const ACCEPT = 'Akceptuję', CANCEL = 'Anuluj';

  // P21 pkt 3
  const BTN_NICK = 'Zgłoś pseudonim', BTN_GROUP = 'Zgłoś nazwę grupy', BTN_REPORT = 'Zgłoś';
  const MSG_SENT = 'Dziękujemy. Sprawdzimy zgłoszenie w ciągu 7 dni.';
  const MSG_DUPLICATE = 'To zgłoszenie już do nas trafiło.';
  const MSG_OFFLINE = 'Brak połączenia z internetem. Zgłoszenie wyślesz, gdy połączenie wróci.';
  const MSG_RULES_NEEDED = 'Aby ustawić pseudonim albo korzystać z grup, zaakceptuj zasady grup i pseudonimów.';

  /** Pytanie przed zgłoszeniem (zwykły tekst – w HTML trzeba go zabezpieczyć esc()). */
  const confirmText = name => `Zgłosić „${name}” jako niezgodne z zasadami grup? Zgłoszony nie zobaczy, kto go zgłosił.`;

  /** Czy przed zapisem pseudonimu / grupy trzeba pokazać okno zasad. profile = wiersz profiles (lub null). */
  const needsAcceptance = profile => !(profile && profile.rules_accepted_at);

  /** 4a (v2.9.26, P22 pkt 2): okno zasad przy uruchomieniu dla obecnych użytkowników – tylko gdy zasady
   *  nie są zaakceptowane, a konto ma pseudonim albo należy do grupy; bez internetu – bez okna.
   *  profile = wiersz profiles (null = nie wczytano), groups = liczba grup, online = navigator.onLine. */
  const startupPrompt = ({ profile, groups = 0, online = true } = {}) =>
    online !== false && !!profile && needsAcceptance(profile)
    && (String(profile.nick || '').trim() !== '' || Number(groups) > 0);

  /** Komunikat po próbie zgłoszenia: null = wysłano, inaczej obiekt błędu z serwera albo sieci. */
  function reportResult(err) {
    if (!err) return { ok: true, text: MSG_SENT };
    const code = err.code || '', msg = String(err.message || '');
    if (code === '23505' || /duplicate key|reports_once/i.test(msg)) return { ok: true, text: MSG_DUPLICATE };
    if (/Failed to fetch|NetworkError|network|Load failed|timeout/i.test(msg)) return { ok: false, text: MSG_OFFLINE };
    if (/Za dużo zgłoszeń/.test(msg)) return { ok: false, text: 'Za dużo zgłoszeń w ciągu doby. Spróbuj jutro.' };
    return { ok: false, text: 'Nie udało się wysłać zgłoszenia. Spróbuj ponownie później.' };
  }

  const api = {
    TITLE, RULES, ACCEPT, CANCEL, BTN_NICK, BTN_GROUP, BTN_REPORT,
    MSG_SENT, MSG_DUPLICATE, MSG_OFFLINE, MSG_RULES_NEEDED, confirmText, needsAcceptance, startupPrompt, reportResult,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperZasady = api;
})(typeof window !== 'undefined' ? window : globalThis);
