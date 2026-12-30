/* Typer49 – konta użytkowników i synchronizacja zakładów (Supabase).
   Zasada: aplikacja działa zawsze lokalnie (offline-first). Gdy użytkownik jest zalogowany,
   każda zmiana trafia do kolejki i jest wysyłana do chmury; przy braku sieci – później. */
window.Cloud = (() => {
  'use strict';
  const cfg = window.APP_CONFIG || {};
  const QKEY = 'typer.queue';
  const enabled = !!(cfg.supabaseUrl && cfg.supabaseKey && window.supabase && window.supabase.createClient);

  let sb = null, user = null, lastSync = null;
  let shown;                       // konto, którego dane pokazuje aplikacja (ostatnie przekazane do handlers.auth)
  const flushing = new Map();      // trwające wysyłki: konto → obietnica (zawieszona wysyłka A nie blokuje B)
  // now – zegar aplikacji (poprawiony o przesunięcie zegara urządzenia, app.js); domyślnie zegar urządzenia
  const handlers = { auth: () => {}, recovery: () => {}, status: () => {}, rejected: () => {}, now: () => new Date() };

  const saveQ = q => { try { localStorage.setItem(QKEY, JSON.stringify(q)); } catch { /* brak miejsca */ } };
  // Każda operacja w kolejce ma własny identyfikator (qid): po wysyłce usuwamy dokładnie wysłane operacje (Q1-02).
  // Operacje zapisane przez starsze wersje dostają qid przy pierwszym odczycie (od razu zapisany).
  let qseq = 0;
  const newQid = () => Date.now().toString(36) + '-' + (++qseq).toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  // Konto w kolejce (v2.9.30): każda operacja ma „acc” (identyfikator konta, na którym powstała) i „at” (czas dodania).
  // Wysyłamy, pokazujemy i kasujemy przy wylogowaniu tylko operacje danego konta – na wspólnym urządzeniu zmiany osoby A
  // czekają na jej powrót i nigdy nie trafiają na konto osoby B. Operacje ze starszych wersji (bez „acc”) należą do
  // typer.owner; gdy nie wiadomo czyje (acc: null) – nie są wysyłane i znikają po 30 dniach (purgeQ).
  const KEEP_MS = 30 * 24 * 3600 * 1000;
  const owner = () => { try { return JSON.parse(localStorage.getItem('typer.owner')) || null; } catch { return null; } };
  const account = () => shown || owner() || user?.id || null;
  const stamp = () => handlers.now().toISOString();
  const newOp = (op, acc) => ({ ...op, qid: newQid(), acc, at: stamp() });
  const loadQ = () => {
    let q; try { q = JSON.parse(localStorage.getItem(QKEY)) || []; } catch { return []; }
    if (q.some(o => !o.qid || o.acc === undefined || !o.at)) {
      const own = owner();
      q = q.map(o => ({ ...o, qid: o.qid || newQid(), acc: o.acc === undefined ? own : o.acc, at: o.at || stamp() }));
      saveQ(q);
    }
    return q;
  };
  const ownQ = acc => (acc ? loadQ().filter(o => o.acc === acc) : []);
  const dropAccount = acc => { if (acc) saveQ(loadQ().filter(o => o.acc !== acc)); };
  /** Przy uruchomieniu: zmiany kont innych niż konto tego urządzenia usuwamy po 30 dniach od dodania (privacy.html pkt 4).
      Data nieczytelna albo z przyszłości (przestawiony zegar) liczy się od teraz. */
  function purgeQ() {
    const q = loadQ(), acc = account(), now = handlers.now().getTime();
    let changed = false;
    const left = [];
    for (const o of q) {
      const t = Date.parse(o.at);
      if (!(t <= now + 24 * 3600 * 1000)) { left.push({ ...o, at: stamp() }); changed = true; continue; }
      if ((!acc || o.acc !== acc) && now - t > KEEP_MS) { changed = true; continue; }
      left.push(o);
    }
    if (changed) saveQ(left);
  }

  const toRow = b => ({ id: b.id, created_at: b.t, nums: b.nums, method: String(b.method || 'manual').slice(0, 20),
    base: b.base === 'lottoplus' ? 'lottoplus' : 'lotto', plus: !!b.plus, played: !!b.played,
    prize: b.prize != null ? b.prize : null, updated_at: handlers.now().toISOString() });   // Q1-11: poprawiony zegar   // kwota wygranej (bilans), kolumna z etap4_bilans.sql
  const fromRow = r => ({ id: r.id, t: new Date(r.created_at).toISOString(), nums: r.nums.map(Number).sort((a, b) => a - b),
    method: r.method, base: r.base, plus: r.plus, played: r.played,
    ...(r.prize != null ? { prize: Number(r.prize) } : {}), synced: true });

  const isNetErr = e => !e || /fetch|network|Failed|timeout|ECONN|offline/i.test(String(e.message || e)) || e.status === 0;

  // Q1-03: zakłady odrzucone przez serwer (id) – zostają na urządzeniu z oznaczeniem „nie zapisano na koncie”.
  // Lista jest zapamiętana, bo odrzucony zakład nie ma znacznika „synced” i przy każdej synchronizacji próbujemy ponownie.
  const RKEY = 'typer.rejected';
  const loadRej = () => { try { const v = JSON.parse(localStorage.getItem(RKEY)); return new Set(Array.isArray(v) ? v : []); } catch { return new Set(); } };
  const saveRej = set => { try { if (set.size) localStorage.setItem(RKEY, JSON.stringify([...set].slice(-1000))); else localStorage.removeItem(RKEY); } catch { /* brak miejsca */ } };
  function markRejected(ids, rejectedNow) {
    if (!ids.length) return;
    const set = loadRej();
    ids.forEach(id => (rejectedNow ? set.add(id) : set.delete(id)));
    saveRej(set);
  }
  const isRejected = id => loadRej().has(id);

  function status() {
    handlers.status({ enabled, user, pending: ownQ(account()).length, lastSync, online: navigator.onLine });
  }

  // Polskie komunikaty dla typowych błędów logowania
  function plError(e) {
    const m = String(e?.message || e || '');
    const code = String(e?.code || '');
    if (/reauthentication_not_valid/i.test(code) || /nonce.*(invalid|expired)|(invalid|expired).*nonce/i.test(m))
      return 'Kod jest nieprawidłowy albo wygasł. Sprawdź e-mail albo wyślij nowy kod.';
    if (/same_password/i.test(code) || /should be different/i.test(m)) return 'Nowe hasło musi być inne niż obecne.';
    if (/Invalid login credentials/i.test(m)) return 'Nieprawidłowy e-mail lub hasło.';
    if (/Email not confirmed/i.test(m)) return 'Potwierdź najpierw adres e-mail – kliknij link z wiadomości.';
    if (/already registered|already exists/i.test(m)) return 'Konto z tym adresem już istnieje. Zaloguj się.';
    if (/weak_password/i.test(code) || /Password should be|weak/i.test(m)) return 'Hasło jest za krótkie lub za słabe – użyj co najmniej 8 znaków.';
    if (/rate limit|too many/i.test(m)) return 'Za dużo prób. Odczekaj chwilę i spróbuj ponownie.';
    if (/invalid.*email|Unable to validate email/i.test(m)) return 'Nieprawidłowy adres e-mail.';
    if (/duplicate key.*nick|profiles_nick_key/i.test(m)) return 'Ten pseudonim jest już zajęty.';
    if (/profiles_nick_check/i.test(m)) return 'Pseudonim: 3–20 znaków, litery, cyfry, _ . -';
    if (/groups_name_check/i.test(m)) return 'Nazwa grupy: 3–40 znaków.';
    // Q1-05: ograniczenia tabeli bets
    if (/bets_nums_(valid|check)/i.test(m)) return 'Zakład musi mieć 6 różnych liczb od 1 do 49.';
    if (/bets_id_check/i.test(m)) return 'Nieprawidłowy identyfikator zakładu (np. zakład z importowanego pliku).';
    if (/bets_base_check|bets_method_check/i.test(m)) return 'Nieprawidłowe dane zakładu.';
    if (/bets_prize_check/i.test(m)) return 'Nieprawidłowa kwota wygranej.';
    if (/smallint|integer out of range/i.test(m)) return 'Zakład musi mieć 6 różnych liczb od 1 do 49.';
    if (/timestamp|date\/time/i.test(m)) return 'Nieprawidłowa data zakładu.';
    if (/row-level security|permission denied/i.test(m)) return 'Brak uprawnień – zaloguj się ponownie.';
    if (/JWT|session.*(expired|missing)/i.test(m)) return 'Sesja wygasła – zaloguj się ponownie.';
    if (isNetErr(e)) return 'Brak połączenia z serwerem. Sprawdź internet.';
    // komunikaty z naszych funkcji w bazie (raise exception) są po polsku
    if (code === 'P0001' || /[ąćęłńóśźż]/i.test(m)) return m;
    if (m) console.warn('Nieprzetłumaczony błąd serwera:', m);
    return 'Serwer odrzucił operację. Spróbuj ponownie za chwilę.';
  }

  const redirectTo = () => location.origin + location.pathname;

  async function init(h) {
    Object.assign(handlers, h);
    purgeQ();
    if (!enabled) { status(); return; }
    sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey, {
      auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, storageKey: 'typer.auth' },
    });
    sb.auth.onAuthStateChange((event, session) => {
      const prev = user?.id;
      user = session?.user || null;
      if (event === 'PASSWORD_RECOVERY') handlers.recovery();
      if (prev !== user?.id || event === 'SIGNED_IN' || event === 'SIGNED_OUT') {
        // nie wołamy Supabase bezpośrednio w callbacku (zalecenie biblioteki)
        setTimeout(() => { shown = user?.id || null; handlers.auth(user, event); }, 0);
      }
      status();
    });
    const { data } = await sb.auth.getSession();
    user = data.session?.user || null;
    status();
    window.addEventListener('online', () => { status(); flush(); });
    window.addEventListener('offline', status);
  }

  // ---------------------------------------------------------- konto
  async function signUp(email, password) {
    const { data, error } = await sb.auth.signUp({ email, password, options: { emailRedirectTo: redirectTo() } });
    if (error) throw new Error(plError(error));
    // Supabase przy istniejącym adresie zwraca użytkownika bez tożsamości (ochrona przed enumeracją)
    if (data.user && Array.isArray(data.user.identities) && data.user.identities.length === 0)
      throw new Error('Konto z tym adresem już istnieje. Zaloguj się.');
    return { needsConfirm: !data.session };
  }
  async function signIn(email, password) {
    const { error } = await sb.auth.signInWithPassword({ email, password });
    if (error) throw new Error(plError(error));
  }
  async function resetPassword(email) {
    const { error } = await sb.auth.resetPasswordForEmail(email, { redirectTo: redirectTo() });
    if (error) throw new Error(plError(error));
  }
  // A7: przy włączonym „Secure password change” Supabase może zażądać kodu z e-maila (reauthenticate → nonce).
  // Zwraca { needsCode: true }, gdy trzeba poprosić o kod; reset hasła z linku w e-mailu przechodzi bez kodu.
  async function updatePassword(password, nonce) {
    const { error } = await sb.auth.updateUser(nonce ? { password, nonce } : { password });
    if (error) {
      if (!nonce && window.TyperHaslo?.needsReauth(error)) return { needsCode: true };
      throw new Error(plError(error));
    }
    return { needsCode: false };
  }
  async function reauthenticate() {
    const { error } = await sb.auth.reauthenticate();
    if (error) throw new Error(plError(error));
  }
  // Wylogowanie musi działać ZAWSZE – także bez internetu i przy zawieszonym zapytaniu.
  async function signOut() {
    const acc = account();   // kasujemy zmiany tylko tego konta – zmiany innych osób czekają dalej
    // daj maks. 3 s na wysłanie zaległych zmian, potem wyloguj niezależnie od wyniku
    await Promise.race([flush().catch(() => {}), new Promise(r => setTimeout(r, 3000))]);
    // powiadomienia: usuń adres tego urządzenia (maks. 3 s) – bez internetu wystarczy wypisanie u dostawcy
    await Promise.race([pushOffDevice().catch(() => {}), new Promise(r => setTimeout(r, 3000))]);
    try {
      // scope 'local' usuwa sesję z tego urządzenia bez czekania na serwer
      await Promise.race([sb.auth.signOut({ scope: 'local' }), new Promise(r => setTimeout(r, 2000))]);
    } catch (e) { console.warn('signOut:', e); }
    // twarde czyszczenie, gdyby biblioteka nie usunęła sesji (np. błąd sieci)
    try { Object.keys(localStorage).filter(k => k.startsWith('typer.auth')).forEach(k => localStorage.removeItem(k)); } catch { /* ignore */ }
    dropAccount(acc); lastSync = null;
    if (user) { user = null; shown = null; handlers.auth(null, 'SIGNED_OUT'); }   // gdy biblioteka nie wysłała zdarzenia
    status();
  }
  async function deleteAccount() {
    const acc = user?.id || account();
    const { error } = await sb.rpc('delete_my_account');   // usuwa też wszystkie adresy powiadomień konta
    if (error) throw new Error(plError(error));
    dropAccount(acc);
    if (window.TyperPush) await window.TyperPush.unsubscribeLocal().catch(() => {});
    await sb.auth.signOut({ scope: 'local' }).catch(() => {});
    status();
  }
  async function getProfile() {
    const { data, error } = await sb.from('profiles').select('nick, created_at, plan, premium_until, rules_accepted_at').eq('id', user.id).maybeSingle();
    if (error) throw new Error(plError(error));
    return data || {};
  }
  async function setNick(nick) {
    const { error } = await sb.from('profiles').update({ nick: nick || null }).eq('id', user.id);
    if (error) throw new Error(plError(error));
  }

  // ---------------------------------------------------------- ranking i grupy (Etap 2)
  async function rpc(name, args) {
    if (!user) throw new Error('Zaloguj się.');
    const { data, error } = await sb.rpc(name, args);
    if (error) throw new Error(plError(error));
    return data;
  }
  const ranking = (period, groupId) => rpc('ranking', { p_period: period, p_group: groupId || null });
  const myStats = period => rpc('my_stats', { p_period: period }).then(r => (Array.isArray(r) ? r[0] : r) || {});
  const myGroups = () => rpc('my_groups', {});
  const createGroup = name => rpc('create_group', { p_name: name });
  // Zły kod i limit prób (v2.9.31): baza odpowiada błędem 400 z komunikatem, ale bez wyjątku, żeby zapisał się licznik prób
  // (supabase/kody_grup_v2_9_31.sql). Sukces to zawsze id grupy – cokolwiek innego nie może wyglądać jak dołączenie.
  const joinGroup = async code => {
    const r = await rpc('join_group', { p_code: code });
    if (typeof r !== 'string') throw new Error(plError(r));
    return r;
  };
  async function leaveGroup(groupId) {
    const { error } = await sb.from('group_members').delete().eq('group_id', groupId).eq('user_id', user.id);
    if (error) throw new Error(plError(error));
  }
  async function deleteGroup(groupId) {
    const { error } = await sb.from('groups').delete().eq('id', groupId);
    if (error) throw new Error(plError(error));
  }

  // ---------------------------------------------------------- zasady grup i zgłoszenia (v2.9.25, UGC)
  const acceptRules = () => rpc('accept_group_rules', {});
  const groupMembers = groupId => rpc('group_member_list', { p_group: groupId });
  /** Zgłoszenie pseudonimu (target = id członka) albo nazwy grupy (target = null). Zwraca surowy błąd
   *  (z kodem, np. 23505 = już zgłoszone) albo null – komunikat dobiera TyperZasady.reportResult. */
  async function report(groupId, kind, target) {
    if (!user) return { message: 'Zaloguj się.' };
    try {
      const { error } = await sb.from('reports').insert({ group_id: groupId, kind, target_user_id: target || null });
      return error || null;
    } catch (e) { return e; }
  }

  // ---------------------------------------------------------- powiadomienia (Etap 4, krok 3)
  async function pushSave(sub, hide) {
    if (!user) throw new Error('Zaloguj się.');
    const j = sub.toJSON ? sub.toJSON() : sub;
    const { error } = await sb.rpc('push_subscribe', { p_endpoint: j.endpoint, p_p256dh: j.keys.p256dh, p_auth: j.keys.auth, p_hide: !!hide });
    if (error) throw new Error(plError(error));
  }
  async function pushDelete(endpoint) {
    if (!user || !endpoint) return;
    const { error } = await sb.from('push_subscriptions').delete().eq('endpoint', endpoint);
    if (error) throw new Error(plError(error));
  }
  const pushTest = () => rpc('push_test', {});
  // Wyłącza powiadomienia na tym urządzeniu: usuwa adres z bazy (gdy się da) i wypisuje u dostawcy.
  async function pushOffDevice() {
    const TP = window.TyperPush; if (!TP) return;
    const sub = await TP.current(); if (!sub) return;
    try { await pushDelete(sub.endpoint); } catch (e) { console.warn('push delete:', e); }
    await TP.unsubscribeLocal();
  }

  // ---------------------------------------------------------- zakłady
  // Kolejka działa też bez aktywnej sesji, jeśli na urządzeniu jest zalogowany właściciel (typer.owner) –
  // np. bez internetu sesja nie może się odświeżyć. Wyśle się po powrocie połączenia (flush wymaga sesji).
  // Nowa zmiana zastępuje wcześniejszą tylko w obrębie tego samego konta.
  function push(bet) {
    const acc = account(); if (!acc) return;
    const q = loadQ().filter(o => !(o.acc === acc && o.op === 'upsert' && o.bet.id === bet.id));
    q.push(newOp({ op: 'upsert', bet }, acc)); saveQ(q); flush();
  }
  function remove(id) {
    const acc = account(); if (!acc) return;
    const q = loadQ().filter(o => o.acc !== acc || (o.bet?.id !== id && o.id !== id));
    q.push(newOp({ op: 'delete', id }, acc)); saveQ(q); flush();
  }

  // Odmowa dostępu (token wygasł albo należy do innego konta) to nie błąd zakładu – zmiana czeka na ponowne zalogowanie.
  const authErr = e => ['42501', 'PGRST301', 'PGRST302', 'PGRST303'].includes(String(e.code || ''));
  const retryLater = e => isNetErr(e) || e.status >= 500 || authErr(e);   // sieć, serwer, sesja
  const sendUpserts = (ops, uid) => sb.from('bets').upsert(ops.map(o => ({ ...toRow(o.bet), user_id: uid })), { onConflict: 'user_id,id' });
  /** Czy nadal zalogowane jest to konto – w aplikacji i w bibliotece (inna karta mogła zmienić sesję bez zdarzenia tutaj). */
  async function sessionIs(uid) {
    if (user?.id !== uid) return false;
    try {
      const { data } = await sb.auth.getSession();
      return data?.session?.user?.id === uid && user?.id === uid;
    } catch { return false; }
  }
  // Usuwa z kolejki dokładnie te operacje (po qid) – zmiany dopisane w czasie wysyłki zostają.
  function dropSent(ops, uid) {
    const ids = new Set(ops.map(o => o.qid));
    saveQ(loadQ().filter(o => !ids.has(o.qid)));
    const q = ownQ(uid);
    return { q, stuck: q.some(o => ids.has(o.qid)) };   // stuck: nie da się zapisać kolejki – przerwij, zamiast powtarzać
  }

  // Wysyła zmiany zalogowanego konta (i tylko jego). Konto sprawdzamy przed każdym zapytaniem, bo może się zmienić w trakcie.
  function flush() {
    const uid = user?.id;
    if (!uid || !sb) return Promise.resolve();
    if (flushing.has(uid)) return flushing.get(uid);
    const run = (async () => {
      let q = ownQ(uid);
      const rejected = [];
      send: while (q.length && navigator.onLine !== false) {
        // zbiorczo: kolejne upserty w jednym zapytaniu
        const op = q[0];
        let n = 1, error;
        if (!await sessionIs(uid)) break;
        if (op.op === 'upsert') {
          while (n < q.length && n < 200 && q[n].op === 'upsert') n++;
          ({ error } = await sendUpserts(q.slice(0, n), uid));
        } else {
          ({ error } = await sb.from('bets').delete().eq('user_id', uid).eq('id', op.id));
          // przy cudzej sesji baza nie zgłasza błędu, tylko nic nie usuwa – wtedy usunięcie czeka dalej
          if (!error && !await sessionIs(uid)) break;
        }
        let done = q.slice(0, n);
        if (error) {
          if (retryLater(error)) break;                                                     // spróbujemy później
          if (n > 1) {
            // Q1-10: serwer odrzucił partię – wysyłamy pojedynczo, żeby jeden błędny zakład nie blokował pozostałych
            done = [];
            for (const o of q.slice(0, n)) {
              if (!await sessionIs(uid)) { dropSent(done, uid); break send; }
              const { error: e1 } = await sendUpserts([o], uid);
              if (e1 && retryLater(e1)) { dropSent(done, uid); break send; }
              if (e1) { rejected.push(e1); markRejected([o.bet.id], true); console.warn('Pominięto zmianę odrzuconą przez serwer:', e1.message); }
              else { lastSync = new Date(); markRejected([o.bet.id], false); }
              done.push(o);
            }
          } else {
            rejected.push(error); console.warn('Pominięto zmianę odrzuconą przez serwer:', error.message);   // np. błędne dane
            if (op.op === 'upsert') markRejected([op.bet.id], true);
          }
        } else {
          lastSync = new Date();
          markRejected(done.filter(o => o.op === 'upsert').map(o => o.bet.id), false);
        }
        const r = dropSent(done, uid);
        q = r.q;
        if (r.stuck) break;
      }
      if (rejected.length && user?.id === uid) handlers.rejected(rejected.length, plError(rejected[0]));
      status();
    })().finally(() => { flushing.delete(uid); });
    flushing.set(uid, run);
    return run;
  }

  /* Pełna synchronizacja: wysyła kolejkę, pobiera wszystko z chmury i łączy z lokalnymi.
     - lokalny zakład bez znacznika "synced" = nowy → wysyłamy,
     - lokalny ze znacznikiem, a nie ma go w chmurze = usunięty na innym urządzeniu → znika,
     - zmiany tego konta, które czekały w kolejce (np. po wygaśnięciu sesji), wracają na listę.
     listOwner – konto, do którego należy lista (app.js). Zwraca null, gdy to inne konto albo konto zmieniło się w trakcie. */
  async function fullSync(localBets, listOwner = account()) {
    const uid = user?.id;
    if (!uid || account() !== uid || listOwner !== uid) return null;
    const queued = () => ownQ(uid).filter(o => o.op === 'upsert').map(o => o.bet);
    const before = queued();
    await flush();
    const rows = [];
    for (let from = 0; ; from += 1000) {
      const { data, error } = await sb.from('bets').select('*').order('created_at', { ascending: false }).range(from, from + 999);
      if (error) throw new Error(plError(error));
      rows.push(...data);
      if (data.length < 1000) break;
    }
    if (!await sessionIs(uid)) return null;
    const remote = new Map(rows.map(r => [r.id, fromRow(r)]));
    const deleted = new Set(ownQ(uid).filter(o => o.op === 'delete').map(o => o.id));
    deleted.forEach(id => remote.delete(id));   // usunięte offline, jeszcze nie wysłane
    const after = queued(), pendingIds = new Set(after.map(b => b.id));
    const rej0 = loadRej(), fresh = [];
    // z kolejki na listę: czekające na wysłanie i przed chwilą odrzucone przez serwer (przyjęte są już w remote)
    for (const b of [...after, ...before.filter(x => !x.synced && !pendingIds.has(x.id) && rej0.has(x.id))]) {
      if (!remote.has(b.id) && !deleted.has(b.id)) remote.set(b.id, b);
    }
    for (const b of localBets) {
      if (remote.has(b.id) || deleted.has(b.id)) continue;
      if (!b.synced) fresh.push(b);
    }
    if (fresh.length) {
      saveQ([...loadQ(), ...fresh.map(b => newOp({ op: 'upsert', bet: b }, uid))]);
      await flush();
      if (user?.id !== uid) return null;
      // Q1-03: „synced” tylko dla zakładów, które serwer przyjął. Odrzucone i czekające w kolejce (brak sieci)
      // zostają bez znacznika – nie znikną przy następnej synchronizacji.
      const rej = loadRej(), waiting = new Set(queued().map(b => b.id));
      fresh.forEach(b => {
        const ok = !rej.has(b.id) && !waiting.has(b.id);
        const { synced: _s, ...rest } = b;
        remote.set(b.id, ok ? { ...rest, synced: true } : rest);
      });
    }
    lastSync = new Date(); status();
    return [...remote.values()].sort((a, b) => b.t.localeCompare(a.t));
  }

  return {
    get enabled() { return enabled; },
    get user() { return user; },
    init, signUp, signIn, signOut, resetPassword, updatePassword, reauthenticate, deleteAccount, getProfile, setNick,
    ranking, myStats, myGroups, createGroup, joinGroup, leaveGroup, deleteGroup, acceptRules, groupMembers, report,
    pushSave, pushDelete, pushTest, pushOffDevice,
    push, remove, flush, fullSync, pending: () => ownQ(account()).length, isRejected,
  };
})();
