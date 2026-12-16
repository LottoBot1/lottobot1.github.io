/* Typer49 – historia ekranów i okien (UX-01, v2.9.26).
   Przycisk „Wstecz” (Android, aplikacja z Google Play, przeglądarka) wraca do poprzedniego ekranu,
   a gdy otwarte jest okno (potwierdzenie, „Co nowego”, zasady grup) – zamyka je.
   Zasady:
   - każda zmiana ekranu = nowy wpis w historii (pushState) ze stanem { t49, view, depth, root };
   - „Wstecz” na pierwszym wpisie (ekran startowy) działa jak dotąd – wyjście z aplikacji;
   - powrót na „Start” zakładką, gdy aplikacja zaczęła od Startu, cofa historię do początku
     (bez pętli Start → Zakłady → Start → …; „Wstecz” na Starcie znowu zamyka aplikację);
   - odświeżenie strony nie dubluje wpisów (stan z history.state jest rozpoznawany);
   - linki z kotwicą (#join=KOD, #bets z powiadomienia) działają jak dotąd: wpis dostaje stan.
   Logika bez DOM – dostaje obiekty history/location/window, więc działa też w Node (testy: tests/nawigacja.test.js).
   Plik działa w przeglądarce (window.TyperNawigacja) i w Node. */
(function (root) {
  'use strict';

  const SETTLE_MS = 800;    // gdy przeglądarka nie zgłosi popstate po history.go – nie czekamy w nieskończoność

  /**
   * opts: { history, location, win (addEventListener), views: lista nazw ekranów,
   *         currentView(): ekran pokazany teraz, showView(v): pokaż ekran bez zmiany historii }
   */
  function create(opts) {
    const H = opts.history, L = opts.location, views = opts.views || [];
    const hashView = () => { const v = String(L.hash || '').slice(1); return views.includes(v) ? v : null; };
    const valid = s => !!(s && s.t49 === 1 && views.includes(s.view));
    let cur = null;                       // stan bieżącego wpisu
    let busy = false, queue = [], timer = null;   // czekamy na popstate po naszym history.go
    let modalBack = null;                 // zamknięcie otwartego okna (gdy ma swój wpis w historii)

    function settle() {
      busy = false; if (timer) { clearTimeout(timer); timer = null; }
      const q = queue; queue = [];
      q.forEach(f => f());
    }
    const later = f => { if (busy) queue.push(f); else f(); };
    function goBack(n) {
      busy = true;
      timer = setTimeout(settle, SETTLE_MS);
      H.go(-n);
    }

    /** Start strony: przyjmij istniejący stan (odświeżenie) albo nadaj go pierwszemu wpisowi. */
    function init(view) {
      const s = H.state;
      if (valid(s)) {
        cur = { t49: 1, view: s.view, depth: s.depth | 0, root: views.includes(s.root) ? s.root : s.view };
        if (s.modal) H.replaceState(cur, '', L.href);     // okno nie przetrwało odświeżenia – wpis wraca do ekranu
      } else {
        cur = { t49: 1, view, depth: 0, root: view };
        H.replaceState(cur, '', L.href);
      }
      return cur.view;
    }

    /** Użytkownik zmienia ekran (zakładka, przycisk). Ekran pokazuje app.js; tu tylko historia. */
    function navigate(view) {
      later(() => {
        if (!cur || view === cur.view) return;
        if (view === cur.root && cur.depth > 0 && view === 'home') {   // powrót na Start = początek historii
          const n = cur.depth;
          cur = { t49: 1, view, depth: 0, root: cur.root };
          goBack(n);
          return;
        }
        cur = { t49: 1, view, depth: cur.depth + 1, root: cur.root };
        H.pushState(cur, '', '#' + view);
      });
    }

    /** Zmiana adresu bez nowego wpisu (np. #join=KOD → #rank). */
    function replaceHash(hash) {
      later(() => {
        const v = String(hash).replace(/^#/, '');
        if (cur && views.includes(v)) cur = { ...cur, view: v, root: cur.depth === 0 ? v : cur.root };
        H.replaceState(cur, '', hash);
      });
    }

    /** Okno otwarte: własny wpis, żeby „Wstecz” je zamknął. onBack – zamknięcie jak „Anuluj”.
     *  Najwyżej jedno okno naraz (drugie podmienia tylko zamknięcie). Okno otwarte, zanim użytkownik dotknął
     *  strony (np. „Co nowego” przy starcie), nie dostaje wpisu: Chrome pomija przy „Wstecz” wpisy dodane bez
     *  dotknięcia ekranu – „Wstecz” działa wtedy jak przed v2.9.26 (opts.canPush, recenzja v2.9.26). */
    function openModal(onBack) {
      if (modalBack) { modalBack = onBack; return; }
      modalBack = onBack;
      if (opts.canPush && !opts.canPush()) return;
      later(() => {
        if (!modalBack || !cur) return;
        H.pushState({ ...cur, depth: cur.depth + 1, modal: true }, '', L.href);
        cur = { ...cur, depth: cur.depth + 1, modal: true };
      });
    }

    /** Okno zamknięte przyciskiem: usuń jego wpis z historii. */
    function closeModal() {
      if (!modalBack) return;
      modalBack = null;
      later(() => {
        if (cur && cur.modal) { cur = { t49: 1, view: cur.view, depth: cur.depth - 1, root: cur.root }; goBack(1); }
      });
    }

    function onPop(e) {
      const s = e && e.state;
      if (busy) {                                // nasze history.go – tylko zapamiętaj stan
        if (valid(s)) cur = { t49: 1, view: s.view, depth: s.depth | 0, root: s.root || s.view, ...(s.modal ? { modal: true } : {}) };
        settle();
        return;
      }
      if (modalBack && !(valid(s) && s.modal)) {  // „Wstecz” przy otwartym oknie – zamknij je
        const f = modalBack; modalBack = null;
        if (valid(s)) cur = { t49: 1, view: s.view, depth: s.depth | 0, root: s.root || s.view };
        f();
        if (valid(s) && s.view !== opts.currentView()) opts.showView(s.view);
        return;
      }
      if (valid(s)) {
        cur = { t49: 1, view: s.view, depth: s.depth | 0, root: s.root || s.view };
        if (s.modal) { H.replaceState(cur, '', L.href); }   // „Dalej” na wpis zamkniętego okna – zwykły ekran
      } else {
        // wpis bez stanu: kotwica z zewnątrz (#join=KOD, ręcznie wpisany adres) – nadaj stan, ekran z kotwicy
        const v = hashView() || opts.currentView();
        cur = { t49: 1, view: v, depth: cur ? cur.depth + 1 : 0, root: cur ? cur.root : v };
        H.replaceState(cur, '', L.href);
      }
      if (cur.view !== opts.currentView()) opts.showView(cur.view);
    }

    if (opts.win && opts.win.addEventListener) opts.win.addEventListener('popstate', onPop);
    return { init, navigate, replaceHash, openModal, closeModal, onPop, get state() { return cur; }, get busy() { return busy; } };
  }

  const api = { create, SETTLE_MS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TyperNawigacja = api;
})(typeof window !== 'undefined' ? window : globalThis);
