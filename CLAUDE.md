# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

**Typer49** – a Polish-language PWA for the 6/49 number games (Lotto, Lotto Plus): results, statistics, bet generator, automatic checking of the user's bets, accounts with cloud sync, rankings and friend groups. Live at https://lottobot1.github.io/ (GitHub repo `LottoBot1/lottobot1.github.io`, Pages source = GitHub Actions). Backend is Supabase (project ref `ydntwczvpzydwqqwhmof`, EU). All user-facing text, commit messages and docs are in Polish. The owner is non-technical and communicates in Polish – the overview, parts, status and risks sections below are written in Polish for them.

## Opis projektu prostymi słowami

Typer49 to aplikacja dla osób grających w Lotto i Lotto Plus. Otwiera się ją w przeglądarce albo instaluje na telefonie jak zwykłą aplikację. Robi pięć rzeczy:

1. **Pokazuje wyniki.** Sama pobiera wyniki każdego losowania (wtorek, czwartek, sobota ok. 22:00), więc nie trzeba ich nigdzie sprawdzać ani wpisywać.
2. **Pokazuje statystyki.** Które liczby padają często, a które dawno nie padły, oraz jakie pary liczb się powtarzają.
3. **Pomaga wybrać liczby.** Generator proponuje zestawy według różnych metod albo pozwala wybrać liczby samemu. Aplikacja uczciwie informuje, że żadna metoda nie zwiększa szansy wygranej.
4. **Sprawdza Twoje kupony.** Zapisujesz zakład, a po losowaniu aplikacja sama pokazuje, ile liczb trafiłeś.
5. **Pozwala porównywać wyniki ze znajomymi.** Po założeniu konta zakłady są takie same na telefonie i komputerze. Możesz założyć grupę ze znajomymi i porównywać wyniki pod pseudonimem (ranking wszystkich graczy jest wyłączony od v2.9.15).

W przyszłości część funkcji ma być płatna (Premium), a aplikacja ma trafić do sklepu Google Play.

## Główne części projektu

| Część | Za co odpowiada |
|---|---|
| **Strona aplikacji** (`index.html`, `app.css`, `app.js`) | To, co widzi użytkownik: wszystkie ekrany, generator, statystyki, lista zakładów i ich sprawdzanie. |
| **Moduł konta** (`cloud.js`, `config.js`) | Logowanie i wysyłanie zakładów do chmury. Działa też bez internetu, bo zmiany czekają i wysyłają się później. |
| **Tryb offline i instalacja** (`sw.js`, `manifest.webmanifest`, `icons/`) | Działanie bez internetu, ikona i nazwa na ekranie telefonu. |
| **Dane losowań** (`data/*.json`) | Wszystkie wyniki od 1957 r. (Lotto) i od 2012 r. (Lotto Plus). |
| **Automat na GitHubie** (`.github/workflows/`, `scripts/update_data.py`) | Po każdym losowaniu pobiera nowe wyniki, zapisuje je i publikuje stronę na nowo. Codziennie „budzi” też bazę danych. Strażnik (`monitor.yml`, `scripts/monitor.py`) codziennie sprawdza, czy wszystko działa, i alarmuje e-mailem przez healthchecks.io. |
| **Baza danych Supabase** (`supabase/*.sql`) | Przechowuje konta, zakłady, rankingi i grupy, pilnuje, żeby każdy widział tylko swoje dane, i sama pobiera wyniki do rankingów. |
| **Wysyłka e-maili** (ustawienia w Supabase) | Potwierdzenie konta i reset hasła, wysyłane ze skrzynki typer49.kontakt@gmail.com. |
| **Zasady prywatności** (`privacy.html`) | Informacje wymagane przez RODO. |

## Commands

There is no build step, bundler or linter – plain HTML/CSS/vanilla JS served as static files.

- Tests: `node --test tests/*.test.js` (Node's built-in runner; pass the files – Node 22 rejects a bare `tests/` folder). Single test: `node --test --test-name-pattern "zmiana czasu" tests/time.test.js`. Node is not installed on the owner's laptop – tests run on GitHub Actions on every push to any branch, in 6 time zones (`TZ=...`). Push a work branch to run tests without publishing. Monitor tests: `python -m unittest discover -s tests -p "test_*.py"` (also run in the `test` job).

- Local preview (needs an HTTP server; opening `index.html` from disk cannot load `data/*.json`):
  `python -m http.server 8000` from the repo root (Python is not installed on the owner's laptop; any static server works).
- Refresh draw data manually: `python scripts/update_data.py` (stdlib only).
- Deploy: commit and push to `main`. `.github/workflows/update-data.yml` (since v2.9.15, audit A5: workflow-level `permissions: contents: read`; `update-data` gets `contents: write`, `deploy` gets `contents: write`, `pages: write`, `id-token: write`) has three jobs: `test`, `update-data` (main only, never blocked by tests) and `deploy` (main only). When tests pass, the current commit is published and saved as branch `last-good`; when they fail, `last-good` code is published with the fresh `data/` and the run fails, so GitHub e-mails the owner. Publishing (`deploy-pages`) is tried up to 3 times (pauses 60 s, 120 s; after 2 failed attempts the run ends with an error even when the 3rd attempt publishes – test: `symuluj_dwa_bledy_publikacji`) because GitHub's artifact service fails now and then (19.11.2026); test with Run workflow → `symuluj_blad_publikacji`. Pages actions are pinned to exact versions (`configure-pages@v6.0.0`, `upload-pages-artifact@v5.0.0`, `deploy-pages@v5.0.1`). GitHub drops many scheduled runs at busy times (19.11.2026: 2 of 16 ran). The workflow itself commits to `data/`, so `git pull` before pushing. On Windows add `C:\Program Files\Git\cmd` and `C:\Program Files\GitHub CLI` to PATH first; `gh run watch <id>` to follow the deploy.
- Database changes: SQL files in `supabase/` are applied by hand in the Supabase SQL Editor (`schema.sql` first, then `stage2.sql`, then `etap4_bilans.sql`; `*_test.sql` files are rollback-only tests). Both are idempotent – keep new migrations that way.
- Testing SQL logic without leaving data behind: run a `do $$ … $$` block that inserts fake `auth.users`, switches identity with `set_config('request.jwt.claims', json_build_object('sub', <uuid>, 'role','authenticated')::text, true)` + `execute 'set local role authenticated'`, collects results into a jsonb and ends with `raise exception 'WYNIK_TESTU %', res;` – the exception rolls everything back.

## Architecture

### Front end (no framework)
- Script order in `index.html` matters: `config.js` → Supabase UMD from jsDelivr (pinned `@supabase/supabase-js@2.45.4`, with `integrity="sha384-…"` + `crossorigin="anonymous"` since v2.9.15 – audit A2; changing the version = new hash (`openssl dgst -sha384 -binary file | openssl base64 -A`) and the same URL in `sw.js` `CDN`; `sw.js` never serves an opaque cached copy of it) → `cloud.js` (`window.Cloud`) → `time.js` (`window.TyperTime`) → `bilans.js` (`window.TyperBilans`) → `systemy.js` (`window.TyperSystemy`) → `push.js` (`window.TyperPush`) → `dostep.js` (`window.TyperDostep`) → `app.js`. When the CDN or Supabase is unavailable (`Cloud.enabled` false) results, statistics, generator and ticket check keep working; saving bets needs an account (Etap 4, krok 4). A logged-in device stays usable offline: `hasAccount()` = session OR remembered `typer.owner`, and `Cloud.push/remove` queue changes even without an active session.
- `app.js` is one IIFE with a single `state` object. Each screen is `<section id="view-<name>">`; `setView()`/`renderView()` dispatch by name, routing is the URL hash (`VIEWS` list), and `#join=CODE` is a group-invite link handled by `checkJoinLink()`. Views `account`, `rank`, `premium` have no draw-data dependency; others return early until data is loaded.
- Draws come from `data/lotto.json` / `data/lottoplus.json` (`draws: [[no, "YYYY-MM-DD", [6 nums]], …]`), merged with user-entered manual results from localStorage (`withManual`).
- All time logic is in `time.js` and always uses Polish time (Europe/Warsaw via `Intl`, with an EU DST fallback), never the device time zone. Bet settlement (`evalBet` → `TyperTime.targetDraw`): a bet belongs to the **first draw actually present in the data whose 22:00 Warsaw time is strictly after the bet's creation**; only while that draw is not in the data does the Tue/Thu/Sat schedule decide (`pending` / `waiting`). This mirrors `bet_results()` in the database – change both together, and keep `tests/time.test.js` in sync. Every displayed clock time carries the suffix `(czas polski)` (`PL` constant).
- Device clock: app.js never reads `new Date()` for "now"; it uses `now()` = device clock + offset. `syncClock()` measures the offset with a `HEAD manifest.webmanifest?clock=…` request (`cache: 'no-store'`; the service worker ignores HEAD and `?clock`) from the `Date` + `Age` headers and the request duration (`TyperTime.measureOffset`). The offset is saved in `typer.clock` and used offline for at most 24 h (`activeOffset`), then the device clock. Bet time `t` is stored already corrected, so the `bets_ranked` ±15 min check passes even on a wrong device clock. Yellow banner `#clockWarn` above 15 min, with OS-specific instructions (`devicePlatform`). Tests: `tests/clock.test.js`.
- Spending balance (`bilans.js`, free for everyone – responsible gaming): only bets with `played` count. Price (`CENY`) and the fixed 3-hit prize (`TROJKA`) are tables keyed by the **date of the draw the bet belongs to** (from `TT.targetDraw`), not the calendar day of the bet – the 2026 price change happened at 22:10 on 18.08 (first 5 zł draw 20.08). A new price = a new row in the table. Amounts are summed in grosze. `b.prize` (zł, optional) is the user's own amount and overrides the suggestion; suggestion only for exactly 3 Lotto hits with <3 in Plus, 4–6 and Plus wins need manual entry. `prize` syncs via `bets.prize` (`supabase/etap4_bilans.sql`); it does not affect `ranked`. Tests: `tests/bilans.test.js`.
- Abbreviated systems (`systemy.js`, Premium): 7–15 numbers, guarantees `m z k` in `GUARANTEES` (3z3, 3z4, 4z4, 4z5, 5z5), max `MAX_BETS` = 300. Lazy greedy covering on bitmasks with a fixed number of seeded restarts (`RESTARTS`) + removal of redundant bets → deterministic result for the same input; the guarantee is verified on every k-subset before anything is shown. Runs in a Web Worker (`new Worker('systemy.js')`, sync fallback). Saved bets get `method: 'system'`. Above 100 zł (`SYS_CONFIRM_GR`) a confirm modal (`askConfirm`) shows the full amount. `?pomiar=systemy` opens a speed test card (computes all 45 configs, copy button). Limits 7–15 confirmed by the owner's Android test (max 0.5 s); iPhone test still pending. Tests: `tests/systemy.test.js`.
- Access tiers: `config.js` `tiers` (ordered, lowest first) and `featureTiers` (feature → lowest tier). Code uses `hasFeature(name)` / `requireFeature(name, label)` and `userTier()`; `isPremium()` = any tier above free. Moving a feature to a higher tier = edit `featureTiers` only (a new tier also needs a new `profiles.plan` value in the DB). Owner preview: `?jako=darmowy` stores `typer.viewAs = 'free'` on that device only (behaves as free plan with `betaAllPremium` off, blue bar with „Wyłącz podgląd” → `?jako=normalnie`).
- localStorage keys: `lotto2.*` (bets, filters, manual draws, game – legacy prefix kept on purpose so existing users keep data) and `typer.*` (auth session, sync queue, owner id). `lotto2.bets` holds only the account's bets; bets saved on the device without an account live in `lotto2.bets.guest` and move to the account only via the „Przenieś na moje konto” button (new id `dev-…`, copy kept until the cloud confirms). `typer.pendingSave` / `typer.pendingJoin`: a guest's set or group invite waiting for login (max 7 days, `dostep.js`); a waiting set gets the time of the actual save, not of the click. `typer.viewAs`: `free` (`?jako=darmowy`) or `guest` (`?jako=gosc`).
- `sw.js`: shell is network-first with cache fallback, `data/` network-first, the pinned Supabase CDN file cache-first. **Bump `VERSION` whenever shell files change.** New-version bar (`#updateBar`, backlog d): the page remembers the version it runs (`sw.js?wersja=…` fetched at start, offline: the controlling service worker), re-checks on return to the app, `online`, `controllerchange` and every 30 min, and shows „Dostępna nowa wersja – Odśwież” when the server version differs (`TyperWersja.shouldOffer`). Reload only on click; unsaved work (picked numbers, generated sets, system, ticket input) goes through `sessionStorage` `typer.reloadState` (max 10 min, `packSnapshot`/`unpackSnapshot`). The systems Web Worker is created at page start (`prepareSystemWorker`) so an old page never runs a newer `systemy.js`. `VERSION` is the only place with the version number: the bottom of Więcej shows it as „Typer49 v2.9.x” (`wersja.js` asks the active service worker via `postMessage`, fallback: parses `sw.js`; tests `tests/wersja.test.js`).

### Accounts and sync (`cloud.js`)
- Offline-first: every bet change goes to a queue (`typer.queue`) and `flush()` upserts/deletes in batches; network errors leave the queue for later.
- `fullSync()` merge rule: a local bet without `synced` is new → upload; a local bet with `synced` missing from the cloud was deleted on another device → drop; pending queued deletes win over remote rows.
- `signOut()` must never block (timeouts + `scope: 'local'` + manual removal of `typer.auth*`) – this fixed a real "cannot log out on phone" bug.
- Only the public anon key lives in `config.js`; access control is entirely RLS in Postgres.

### Database (Supabase)
- `bets` (PK `user_id,id`), `profiles` (auto-created by trigger on `auth.users`), `draws`, `groups`, `group_members`. Every table has RLS; users only see their own bets.
- `draws` is filled inside Postgres: pg_cron jobs `typer-draws-request` / `typer-draws-process` use pg_net to fetch the Pages JSON every 30 min (no secrets involved).
- Ranking integrity: trigger `bets_ranked` sets `bets.ranked` – true only if the row reached the server within ±15 min of `created_at` and `nums`/`created_at` were never edited. Imported/offline/edited bets never count.
- Global ranking is OFF in the client since v2.9.15 (owner's decision 2.12.2026, no DB change): the `rank` view (hash `#rank`, kept for `#join` links) is the „Grupy” tab and always calls `ranking(period, group)` with a group id; the public-visibility toggle (`public_ranking`) is no longer shown. The DB RPC still answers `ranking(period, null)` for any logged-in user – disable it in SQL if the ranking must be closed server-side.
- RPCs (security definer): `ranking(period, group)`, `my_stats`, `my_groups`, `create_group`, `join_group`, `delete_my_account`. `bet_results` is internal (no execute grant).
- Premium: `profiles.plan` / `premium_until` are not writable by users (column grants allow only `nick`, `public_ranking`). Client gating uses `isPremium()` / `requirePremium()` / `canAddBets()` and `data-premium` attributes (crown badge). `config.js` `betaAllPremium: true` unlocks everything during the beta; `freeLimits` holds the free-plan limits.

### Data pipeline
GitHub Action cron (Tue/Thu/Sat every 15 min 20:05–23:50 UTC, deploy only when data changed; Wed/Fri/Sun 05:15 + daily 12:00) → `scripts/update_data.py` downloads `mbnet.com.pl/dl.txt` and `dl_plus.txt` (lotto.pl's API returns 403; since v2.9.8 only when needed – `UPDATE_MODE` set in the workflow: `push` = no download, `full` = daily 12:00 UTC and manual runs, `auto` = other scheduled runs, only while the last scheduled Tue/Thu/Sat draw is missing (`should_download`, tests `tests/test_update_data.py`); a draw on an unusual day is picked up by the 12:00 run at the latest) → merges **by draw number, never by date** (old years had several draws per day; merging by date once deleted 956 draws) and refuses to write fewer draws than already stored → commits `data/` → deploys Pages → Supabase imports from Pages (`request_draws`/`process_draws`; importer appends only numbers greater than the last one in the DB, never overwrites). Fallback (`supabase/wyniki_z_repozytorium.sql`, 20.11.2026): when a scheduled draw (`draw_time_pl`, Europe/Warsaw) is missing in the DB (`draw_missing`, looks back 3 days), `request_draws` also fetches the same files from `raw.githubusercontent.com` (branch main). Rollback script and pre-change state: `kopie_zapasowe/` (local only, not in git).

### Monitoring („Strażnik”)
`.github/workflows/monitor.yml` runs `scripts/monitor.py` (stdlib only) daily at 06:30 UTC, after draws (Wed/Fri/Sun 02:15 UTC) and on draw nights (Tue/Thu/Sat 23:30 UTC). Checks: published results not older than 3.5 days and, 2.5 h after a scheduled draw (Tue/Thu/Sat 22:00 Warsaw), that draw present on the site (`missing_draw_problem`; both alert texts must keep the holiday sentence), no gaps in draw numbers on the site and in the last 20 DB draws, same date and numbers in DB and on the site (`numbering_problem`), latest `update-data.yml` run on main succeeded, Supabase `draws` caught up with the site within 8 h of the draw, post-draw push notifications sent within 3 h and none failed (`push_health()` RPC, public key; `push_problem`), Gmail SMTP login (no e-mail sent). Rules from the owner: Supabase is queried **only with the public key from `config.js`** (`key_is_public` refuses anything else – never `service_role`); Gmail login **at most once per UTC day** (the script writes `.gmail-checked`, the workflow stores it in the Actions cache keyed by date). Result goes to healthchecks.io (`HC_PING_URL` secret: success ping or `/fail` with the Polish report), which e-mails the owner and also alerts when no ping arrives (GitHub Actions stopped). On problems the job also fails, so GitHub e-mails as a second channel. Secrets: `HC_PING_URL`, `GMAIL_MONITOR_PASSWORD` (a separate Gmail app password „typer49-straznik”, not the Supabase one). healthchecks.io check „Typer49 Strażnik”: Period 1 day, Grace 12 h, e-mail integration on (configured 19.11.2026). Manual run: Actions → Strażnik → Run workflow (`test_alarm`, `check_gmail`). Tests: `tests/test_monitor.py` (Python `unittest`, run in the `test` job).

## Stan projektu

### Skończone i sprawdzone w działaniu
- Wyniki pobierane automatycznie: pełna historia Lotto i Lotto Plus.
- Statystyki, generator z filtrami, ręczny wybór liczb, sprawdzanie kuponu na całej historii.
- Zapisywanie zakładów i rozliczanie ich z właściwym losowaniem, zawsze według czasu polskiego, niezależnie od strefy urządzenia. Zasada jest taka sama w aplikacji i w bazie. Przy wdrożeniu (18.11.2026) żaden z 10 zapisanych zakładów nie zmienił losowania. Godziny w aplikacji mają dopisek „(czas polski)”.
- Zegar urządzenia (19.11.2026): aplikacja sprawdza prawdziwy czas na serwerze i zapisuje zakłady z prawdziwą godziną, nawet gdy zegar telefonu jest przestawiony. Gdy różnica przekracza 15 min, pokazuje żółty pasek ze wskazówką, jak włączyć automatyczny czas (osobno dla Androida, iPhone'a i innych systemów). Bez internetu używa ostatniego pomiaru najwyżej przez 24 h, potem zegara telefonu.
- Automatyczne testy logiki czasu i zegara urządzenia (14 + 12 testów × 6 stref czasowych) na GitHubie przy każdej zmianie. Nieudane testy blokują publikację kodu, ale nie aktualizację wyników.
- Import starego pliku `user_bets.csv` z poprzedniej wersji programu, eksport i import kopii.
- Instalacja na telefonie i działanie bez internetu.
- Konta: rejestracja z potwierdzeniem e-mailem, logowanie, reset hasła, wylogowanie (także na telefonie), usuwanie konta.
- Synchronizacja zakładów między urządzeniami.
- Grupy znajomych z zaproszeniami (ranking globalny wyłączony w aplikacji od v2.9.15, 2.12.2026; baza bez zmian). Logika bazy jest przetestowana na fikcyjnych kontach, a ranking sprawdził właściciel na prawdziwych zakładach po losowaniu (wtorek 17.11.2026). Działa poprawnie.

### Niedokończone albo prowizoryczne
- **Premium nie ma płatności.** Wszystko jest darmowe dzięki przełącznikowi `betaAllPremium`. Przycisk „Kup Premium” jest nieaktywny.
- **Limity wersji darmowej działają tylko w aplikacji, nie na serwerze.** Gdy ruszą płatności, limity trzeba będzie też egzekwować w bazie, bo inaczej da się je obejść.
- **Bilans wydatków (Etap 4, krok 1) – opublikowany 19.11.2026, synchronizację kwoty między urządzeniami potwierdził właściciel.** Karta „💰 Bilans” na ekranie Zakłady: wydane, wygrane i bilans za miesiąc, rok i od początku. Liczą się tylko zakłady „Zagrany”. Ceny zależą od daty losowania (2 zł, 3 zł od 9.10.2009, 5 zł od losowania 20.08.2026, Plus +1 zł). Przy trójce aplikacja podpowiada 24 zł / 35 zł, inne wygrane wpisuje się ręcznie. SQL jest już w bazie (19.11.2026: test `etap4_bilans_test.sql` – wszystkie 7 pól true, potem `etap4_bilans.sql`, kolumna `bets.prize numeric(11,2)` potwierdzona). Data zmiany ceny z 2009 r. (9.10) pochodzi od właściciela – źródła potwierdzają tylko październik 2009.
- **Systemy skrócone (Etap 4, krok 2) – opublikowane 19.11.2026.** Generator → „🧩 System”: 7–15 liczb, gwarancja 3 z 3 / 3 z 4 / 4 z 4 / 4 z 5 / 5 z 5, koszt dużą czcionką, potwierdzenie powyżej 100 zł, najwyżej 300 zakładów (5 z 5 przy 14–15 liczbach przekracza limit i nie da się go zapisać). Funkcja Premium (w testach darmowa przez `betaAllPremium`). Limity ustalone na podstawie pomiaru na Androidzie właściciela (19.11.2026, Chrome, 8 rdzeni): najcięższy system 0,5 s, więc szybkość nie wymaga ograniczeń. Algorytm czasem daje kilka zakładów więcej niż najlepsze znane systemy, ale gwarancja jest zawsze sprawdzana.
- **Otwarty punkt: pomiar systemów na iPhonie** (Safari, najlepiej w aplikacji zainstalowanej na ekranie początkowym) – adres `https://lottobot1.github.io/?pomiar=systemy`. Liczenie jest w tle, więc wolniejszy telefon nie zawiesi ekranu; gdyby jakiś system liczył się wyraźnie dłużej niż kilka sekund, obniżyć limit liczb dla tej gwarancji.
- **Podgląd jako użytkownik darmowy:** `https://lottobot1.github.io/?jako=darmowy` (tylko na tym urządzeniu), wyłączenie: `?jako=normalnie` albo link na niebieskim pasku.
- **Powiadomienia po losowaniu (Etap 4, krok 3) – część A opublikowana i sprawdzona 19.11.2026.** Właściciel potwierdził na Androidzie, że próbne powiadomienie dociera. Dziennik funkcji: 3 próby, region `eu-central-1`, ostatnia na 2 urządzenia (Chrome i zainstalowana aplikacja), 0 błędów. Więcej → Powiadomienia: przełącznik, „Ukryj szczegóły na zablokowanym ekranie”, próbne powiadomienie (raz na minutę). W bazie: `supabase/etap4_powiadomienia.sql` (test 18/18 true, potem właściwy plik). Funkcja Supabase `powiadomienia` (kod: `supabase/functions/powiadomienia/index.ts`, wklejany ręcznie w panelu, „Verify JWT” wyłączone, chroni ją hasło `typer_push_secret` z Vault), sekret `VAPID_PRIVATE_JWK` w Edge Functions → Secrets, klucz publiczny w `config.js`. Baza woła funkcję z nagłówkiem `x-region: eu-central-1`. Otwarty punkt: test na iPhonie.
- **Powiadomienia po losowaniu – część B – opublikowana 19.11.2026 wieczorem (baza, funkcja, aplikacja v2.8.0, Strażnik, automat co 15 min w noce losowań). Potwierdzone na losowaniach 19.11 i 21.11.2026** (dziennik `push_runs`: wysłane za 1. próbą, 0 błędów). Powiadomienie dostają tylko osoby z zakładem na dane losowanie (decyzja właściciela), liczą się wszystkie zakłady, nie tylko rankingowe. Baza: w noce losowań `draws_night_tick()` co 10 min (pobranie + `push_draw_check()`), `typer-push-check` co 30 min (spóźnione wyniki, ponowne próby, najwyżej 3), wysyłka tylko do 12 h po losowaniu i po wynikach Lotto Plus (albo po 3 h). Strażnik: `push_health()` kluczem publicznym, alarm 3 h po losowaniu. `supabase/etap4_powiadomienia_b.sql` (test `etap4_powiadomienia_b_test.sql` 19/19 true, potem właściwy plik), tryb `draw` w funkcji `powiadomienia` (wdrożony w panelu). Pierwszy prawdziwy test: losowanie 19.11.2026, właściciel zapisał zakład „Zagrany” i zestaw tylko zapisany; sprawdzenie dziennika zaplanowane na 20.11 rano. Dziennik wysyłek: tabela `push_runs` (bez danych osobowych), szczegóły w Edge Functions → powiadomienia → Logs.
- **✅ Funkcja powiadomienia – nowa treść wdrożona w Supabase 25.11.2026 o 8:36 (czas polski).** Kod z commita `8010382` (`supabase/functions/powiadomienia/index.ts`, „Najwięcej trafień w Twoich zagranych zakładach/zapisanych zestawach: …”), SHA-256 wdrożonego kodu `558ad826…d97f` zgodny z repozytorium, „Verify JWT” nadal wyłączone, zapytanie bez hasła odrzucone (403), bez wysyłki. Kopia poprzedniej wersji (commit `cbd58df`): `powiadomienia_poprzednia.ts` na pulpicie. Pierwsza prawdziwa wysyłka nową wersją: losowanie 26.11.2026.
- **Wyłącznik awaryjny powiadomień po losowaniu** (SQL Editor → New query → wklej → Run):
  - Wyłącz: `select cron.alter_job(jobid, active := false) from cron.job where jobname in ('typer-draws-night-a', 'typer-draws-night-b', 'typer-push-check');`
  - Włącz: `select cron.alter_job(jobid, active := true) from cron.job where jobname in ('typer-draws-night-a', 'typer-draws-night-b', 'typer-push-check');`
  - Sprawdź stan: `select jobname, active from cron.job where jobname like 'typer-%' order by jobname;`
  - Po wyłączeniu: automatyczne powiadomienia stają od razu (wysyłka, która właśnie trwa, dokończy się – to kilka sekund). Wyniki nadal przychodzą do bazy co 30 min (zadania `typer-draws-request/process` zostają), ranking działa, próbne powiadomienie działa. Ponowne uruchomienie `etap4_powiadomienia_b.sql` włącza zadania z powrotem.
- **Logowanie wymagane do zapisywania (Etap 4, krok 4) – opublikowane i sprawdzone 20.11.2026 (v2.9.0).** Bez konta: Start, Statystyki, Generator, sprawdzanie kuponu. Zapis zakładu wymaga konta, a zestaw zapisany przed logowaniem zapisuje się sam po zalogowaniu. Zakłady przeniesione z urządzenia nie liczą się do rankingu. Otwarty punkt: test na iPhonie.
- **Powiadomienia po wylogowaniu i zalogowaniu – poprawka opublikowana 20.11.2026 (v2.9.2).** Wylogowanie wyłącza powiadomienia na urządzeniu (adres usuwany z bazy, jak dotąd) i czyści komunikat; bez konta przełącznik jest nieaktywny z tekstem „Zaloguj się, aby włączyć powiadomienia”. Po ponownym zalogowaniu powiadomienia włączają się same, jeśli to konto włączyło je wcześniej na tym urządzeniu (`typer.pushWanted`, kasowany przy wyłączeniu przełącznikiem i usunięciu konta) i przeglądarka ma już zgodę (`TyperPush.autoEnable`, test w `tests/push.test.js`). Właściciel potwierdził na Androidzie (20.11.2026), że przełącznik włącza się sam, a próbne powiadomienie po automatycznym włączeniu dociera. Otwarty punkt: iPhone (Safari może wymagać stuknięcia – wtedy podpowiedź przy przełączniku).
- **Reklam jeszcze nie ma.**
- **Brak regulaminu.** Jest tylko polityka prywatności, a regulamin będzie potrzebny przed płatną subskrypcją i Google Play.
- **Tymczasowa infrastruktura:**
  - adres `lottobot1.github.io` zamiast własnej domeny;
  - e-maile z Gmaila (limit ok. 500 dziennie);
  - Dane wyników z mbnet.com.pl: licencja CC0 (strona Bazy losowań), sprawdzona 22.11 i 27.11.2026; dowód: zrzut ekranu + PDF z 22.11. Sprawdzać raz na kwartał i przed Premium/reklamami.
- **Automatyczne testy obejmują tylko logikę czasu, zegar urządzenia, bilans wydatków, systemy skrócone, reguły dostępu bez konta (`tests/dostep.test.js`) i progi alarmów Strażnika.** Reszta (synchronizacja, ranking w aplikacji, generator) jest sprawdzana ręcznie.
- **Korekta zegara bez internetu jest przybliżona.** Gdy ktoś przestawi zegar bez internetu, aplikacja do 24 h liczy według starego pomiaru. Po połączeniu z internetem od razu mierzy na nowo.

## Problemy i ryzyka w kodzie

- **Przestawiony zegar urządzenia** – obsłużony (Etap 1, krok 2). Zostaje jedno ryzyko: zakład zapisany bez internetu przez kogoś, kto nigdy nie był online albo jest offline od ponad 24 h, ma godzinę z zegara telefonu. Taki zakład i tak nie liczy się do rankingu, ale może trafić do złego losowania.
- **Terminarz losowań (wt/czw/sob 22:00) jest wpisany na stałe.** Rozliczanie opiera się na losowaniach, które faktycznie są w danych, więc odwołane lub przesunięte losowanie nie psuje przypisania. Terminarz decyduje tylko o odliczaniu i o statusie „oczekuje”, a przy przesuniętym losowaniu przez chwilę może pokazać zły termin. Gdyby losowanie odbyło się o innej godzinie niż 22:00, przypisanie zakładów zapisanych w tym czasie mogłoby się różnić od rzeczywistego.
- **Jedno źródło wyników.** Jeśli mbnet.com.pl zmieni format, adres albo zablokuje automat, wyniki przestaną się aktualizować. Skrypt nie usunie danych, ale nowych nie będzie. Źródło działa też tylko przez nieszyfrowane `http`.
- **Wpisane na stałe adresy.**
  - Baza pobiera wyniki z `lottobot1.github.io`, więc zmiana adresu strony (np. własna domena) przerwie import, dopóki nie zmieni się SQL. Zapasowy import czyta też repozytorium `LottoBot1/lottobot1.github.io` (gałąź main) – zmiana nazwy repozytorium wyłączy zapas.
  - Krok „budzenia” bazy w automacie odczytuje klucz z `config.js` prostym wzorcem tekstowym, więc zmiana formatu tego pliku go zepsuje.
- **Wydajność przy dużej liczbie użytkowników.**
  - Ranking jest liczony od zera przy każdym wyświetleniu, przez przejrzenie wszystkich zakładów wszystkich graczy.
  - Każdy zapis zakładu liczy wszystkie zakłady użytkownika (limit 5000).
  - Aplikacja przy każdym powrocie na ekran pobiera z chmury wszystkie zakłady.
  
  Przy kilkuset osobach to nie problem, przy tysiącach będzie wolno.
- **Konflikty między urządzeniami.** Gdy ten sam zakład zostanie zmieniony na dwóch urządzeniach (np. „Zagrany”), wygrywa zmiana wysłana później, bez ostrzeżenia.
- **Bezpieczeństwo HTML.** Ekrany są budowane z tekstu (`innerHTML`, 38 miejsc w `app.js`). Dane od użytkowników (pseudonimy, nazwy grup) są zabezpieczane funkcją `esc()`. Każda nowa funkcja, która o tym zapomni, otworzy lukę.
- **Kody zaproszeń** mają 8 znaków i nie ma limitu prób dołączenia. Odgadnięcie kodu jest bardzo mało prawdopodobne, ale technicznie możliwe przy masowych próbach.
- **Zależności, które mogą się zestarzeć.**
  - Biblioteka Supabase jest przypięta do starszej wersji 2.45.4.
  - Używany jest „starszy” typ klucza (anon JWT), a Supabase zaleca nowe klucze „publishable”. Jeśli wyłączy stare, logowanie przestanie działać do czasu podmiany klucza.
- **Awarie e-maili.** Zmiana hasła do skrzynki typer49.kontakt@gmail.com unieważnia hasła aplikacji i e-maile przestają wychodzić. Strażnik wykrywa to raz dziennie przez próbne logowanie. Nie wykryje za to przekroczenia limitu Gmaila (ok. 500 dziennie) ani błędnych ustawień SMTP w samym Supabase.
- **Darmowy plan Supabase** usypia bazę po 7 dniach bez ruchu i ma limity. Chroni przed tym codzienny automat. Gdy automat GitHuba przestanie działać, baza zaśnie, ale healthchecks.io zaalarmuje o braku meldunków Strażnika.
- **Alarmy Strażnika przychodzą tylko przy zmianie stanu.** healthchecks.io wysyła e-mail, gdy stan zmieni się z „OK” na „problem” i z powrotem. Nowy problem, który pojawi się, zanim stary zostanie naprawiony, nie da osobnego e-maila z healthchecks.io. Każdy nieudany przebieg da za to e-mail z GitHuba.
- **Fałszywe alarmy w święta.** Gdy losowanie zostanie odwołane lub przesunięte, przerwa może przekroczyć 3,5 dnia.
- **Ryzyka prawne przy zarabianiu:** znak towarowy „Lotto”, ograniczenia reklamy gier hazardowych, licencja na dane – dane mbnet: CC0, rozwiązane 27.11.2026. Szczegóły są w zasadach projektu poniżej.

## Project rules

- Keep the public project anonymous: commit as `lotto-bot <357825526+LottoBot1@users.noreply.github.com>` (noreply of the LottoBot1 organization; set in the repo's git config and in `update-data.yml`; since 22.11.2026 – the old `lotto-bot@users.noreply.github.com` was attributed by GitHub to an unrelated organization „Lotto-Bot”, history not rewritten) and never put the owner's real name or personal GitHub username into code, commits or docs. **Wyjątek (świadoma decyzja właściciela, 25.11.2026):** imię i nazwisko administratora danych jest podane w `privacy.html`, pkt 1 (wymóg RODO art. 13) – tylko tam, nigdzie indziej w kodzie, commitach ani dokumentach.
- Nie akceptować za właściciela warunków, licencji ani umów (np. `winget --accept-…-agreements`, sklepy, usługi, regulaminy). Najpierw zapytać i pokazać, co jest do zaakceptowania.
- **„Co nowego”: przy każdej nowej wersji widocznej dla użytkownika dopisz wpis na górze listy w `zmiany.js`** (jedyne źródło: numer jak w `sw.js`, data, 1–4 krótkie punkty prostym językiem; słownictwo jak niżej, bez zapowiedzi, Premium i reklam). Zmian niewidocznych (automaty, Strażnik, testy) nie wpisujemy – wersja bez wpisu nie pokazuje okienka. Testy: `tests/zmiany.test.js`.
- Zewnętrzne biblioteki zawsze z przypiętą wersją (dokładny numer, bez `^`, `~` ani „latest”), np. `@supabase/supabase-js@2.45.4`, `npm:@pushforge/builder@2.0.5` w funkcji Supabase.
- Don't use "Lotto" as the product name or imitate Totalizator Sportowy branding (trademark); game names are used only descriptively. Footer note (bottom of Więcej, `#appFooter`, exact wording since v2.9.15): „Typer49 jest aplikacją niezależną, niepowiązaną z Totalizatorem Sportowym. Lotto i Lotto Plus są znakami towarowymi Totalizatora Sportowego sp. z o.o.”
- Aplikacja musi działać na Androidzie (Chrome) i iPhonie (Safari, także zainstalowana na ekranie początkowym). Każdą zmianę sprawdzaj pod kątem obu systemów, a różnice opisuj właścicielowi.
- Never claim the app improves the chance of winning (store policy and consumer law); keep the 18+/responsible-gaming notes.
  - Słownictwo w UI (zgodność prawna, runda 2, 22.11.2026, v2.9.6): bez „gorące/zimne”, „model”, „AI”, „sieć neuronowa”, „zaległość”, „faworyzuje”, „gwarancja” bez warunku, zachęt typu „zagraj”, „rywalizuj”. Używać: „najczęstsze/najrzadsze (w wybranym okresie)”, „ważona częstość”, „przerwa”, „porównuj wyniki”. Stałe komunikaty: linia pod „Losuj zestawy”, linia pod mapą w Statystykach, rozwijana sekcja „O aplikacji i odpowiedzialna gra” w Więcej (`#aboutApp`, link `data-about`). Runda 3 (v2.9.7): ekran 18+ przy pierwszym uruchomieniu (`#ageGate`, localStorage `typer.adult` = `{v:1, at}`, reguła `TyperDostep.adultConfirmed`, test w `tests/dostep.test.js`; tylko zasłania aplikację – service worker, powiadomienia i zapis zestawu gościa działają pod spodem; skrypt w `<head>` ukrywa ekran od razu, gdy już potwierdzono), link „Pomoc w problemach z hazardem: www.uzaleznieniabehawioralne.pl” w sekcji „O aplikacji…”, źródło wyników z jednej stałej `APP_CONFIG.dataSource` w `config.js`. Numer telefonu pomocy i regulamin czekają na projekt prawny. Runda 4 (v2.9.8): ranking bez medali (zwykłe numery miejsc), bez „bądź pierwszy!”, „najlepszy” → „najwięcej trafień” (także w treści powiadomień – funkcja `powiadomienia` wymaga ponownego wklejenia w panelu Supabase), zdanie „Wyniki są losowe i nie świadczą o umiejętnościach.” pod rankingiem i w Moich grupach.
- E-mails go through custom SMTP (Gmail app password, entered by the owner). Security-related Supabase settings (e.g. "Confirm email") are the owner's decision – don't change them.

## Cele i plan pracy

### Cel
Projekt zaczął się jako hobby i nauka, teraz ma stać się źródłem zarobku. Celem jest jak najwięcej użytkowników. Właściciel ma ok. 10 h tygodniowo i jest gotów na rozsądne wydatki (domena, konto Google Play, porada prawna).

### Kolejność prac (nie przeskakuj etapów bez zgody właściciela)
Punkty poniżej to **Etap 1–6**. Tylko tak nazywamy etapy w rozmowach, commitach i dokumentach. Mniejsze części etapu to kroki (np. „Etap 1, krok 2”). Nazwa pliku `supabase/stage2.sql` pochodzi z wcześniejszego podziału prac i nie oznacza Etapu 2.

- **Etap 1** ✅ (zrobione 18–19.11.2026) Poprawka czasu: rozliczanie zakładów zawsze według czasu polskiego (Europe/Warsaw), niezależnie od strefy i zegara urządzenia, zgodnie z logiką bazy (`bet_results`). Ostrzeżenie dla użytkownika, gdy zegar urządzenia jest przestawiony o więcej niż 15 min. Do tej logiki powstaje automatyczny test.
- **Etap 2** ✅ (zrobione 19.11.2026) Szybkie poprawki: napis „rankingi (wkrótce)”, przestarzały README.md, ekran Premium bez wzmianek o Google Play (aplikacja działa też na iPhonie).
- **Etap 3** ✅ (19.11.2026 – skonfigurowany, próbny alarm dotarł e-mailem) Ostrzeżenia o awariach: właściciel dostaje e-mail, gdy przez ponad 3,5 dnia nie przyjdą nowe wyniki, gdy automat GitHuba się wysypie lub stanie, gdy baza przestanie pobierać wyniki lub gdy przestanie działać hasło do Gmaila. Rozwiązanie: Strażnik + healthchecks.io (szczegóły w „Monitoring”).
- **Etap 4** Nowe funkcje, każda osobno: bilans wydatków (krok 1 ✅ 19.11.2026), systemy skrócone (krok 2 ✅ 19.11.2026; pomiar na iPhonie do zrobienia), powiadomienia po losowaniu (krok 3 ✅), logowanie wymagane do zapisywania (krok 4 ✅ 20.11.2026; test na iPhonie do zrobienia).
  - Ceny i wygrane zmieniają się rzadko: przy kolejnej zmianie dopisz linijkę w tabelach `CENY` / `TROJKA` w `bilans.js` (data = pierwsze losowanie po nowej cenie) i test w `tests/bilans.test.js`.
  - **Krok 3 – powiadomienia po losowaniu (plan zatwierdzony przez właściciela 19.11.2026; część A ✅ 19.11.2026, część B opublikowana 19.11.2026).**
    - Plan:
      - Przełącznik „Powiadomienia po losowaniu” w Więcej → Powiadomienia. Po włączeniu prośba o zgodę telefonu. Kliknięcie powiadomienia otwiera Zakłady. Przycisk „Wyślij próbne powiadomienie”.
      - Android: przeglądarka i zainstalowana aplikacja. iPhone: tylko aplikacja na ekranie początkowym, iOS 16.4+. W Safari bez instalacji pokazać instrukcję instalacji.
      - Baza: tabela adresów powiadomień urządzeń (każdy widzi tylko swoje) i tabela wysłanych powiadomień (bez duplikatów).
      - Edge Function w Supabase: rozlicza zakłady tak samo jak ranking (`bet_results`), wysyła powiadomienia, usuwa martwe adresy.
      - pg_cron: wt/czw/sob 22:00–2:00 (czas polski) co 10 min sprawdza nowe losowanie i uruchamia funkcję.
      - Część A: baza, przełącznik i próbne powiadomienie. Część B: automatyczne powiadomienia po losowaniu – dopiero gdy A zadziała.
      - Najpierw sprawdzić, czy biblioteka web-push działa w funkcjach Supabase; jeśli nie – powiedzieć i zaproponować inną drogę.
    - Decyzje właściciela: tylko dla zalogowanych; darmowe dla wszystkich; liczba trafień w treści tylko przy 3+, w pozostałych przypadkach neutralnie „wyniki są, zakłady rozliczone”; bez zachęt do grania; wysyłka od razu po wynikach; `service_role` tylko wewnątrz funkcji Supabase, a funkcja przyjmuje polecenia tylko od pg_cron z hasłem z Vault. Zasada „Strażnik używa tylko klucza publicznego” zostaje.
    - Warunki właściciela:
      1. Przy wylogowaniu usuwać adres powiadomień tego urządzenia. Przy usuwaniu konta (`delete_my_account`) usuwać wszystkie adresy powiadomień użytkownika.
      2. Przed udostępnieniem uzupełnić `privacy.html`: jakie dane zapisujemy (adres powiadomień urządzenia), po co, jak długo, i że powiadomienia przechodzą przez serwery Google, Apple lub Mozilli zależnie od przeglądarki. Tekst pokazać właścicielowi przed publikacją.
      3. W treści rozróżniać zakład „Zagrany” („Twój zagrany zakład ma 3 trafienia”) od zestawu tylko zapisanego („Twój zapisany zestaw ma 3 trafienia”).
      4. Przełącznik „Ukryj szczegóły na zablokowanym ekranie”, domyślnie wyłączony. Po włączeniu treść to tylko „Nowe wyniki w Typer49”.
      5. W noce losowań (wt/czw/sob 22:00–2:00) baza pobiera wyniki co 10 minut zamiast co 30.
      6. Strażnik (w części B): alarm, jeśli po losowaniu funkcja powiadomień się nie uruchomiła albo zakończyła błędem.
      7. Próbne powiadomienie najwyżej raz na minutę na użytkownika.
      8. Klucz prywatny VAPID pokazać właścicielowi tylko raz, z instrukcją, gdzie go wkleić w Supabase. Nie zapisywać go w żadnym pliku w repozytorium.
      9. Część A sprawdzamy na Androidzie właściciela. **Otwarty punkt: test powiadomień na iPhonie** (właściciel nie ma teraz iPhone'a).
  - **Krok 4 – logowanie wymagane do zapisywania ✅ (zamknięty 20.11.2026).** Test SQL (29/29, w tym reguły dostępu RLS) i `etap4_logowanie.sql` uruchomione w bazie; scalenie `fa9a8b4`, publikacja v2.9.0. Na żywej stronie sprawdzone: bez konta działają Start, Statystyki, Generator i sprawdzanie kuponu, a zapis prowadzi do logowania. Właściciel potwierdził na Androidzie, że zestaw zapisany bez konta pojawia się w Zakładach po zalogowaniu. Wycofanie migracji: `kopie_zapasowe/wycofanie_etap4_logowanie.sql` (lokalnie). Otwarty punkt: test na iPhonie.
    - Bez konta: Start, Statystyki, Generator (generowanie i podgląd zestawów), sprawdzanie kuponu na historii losowań.
    - Z kontem: zapisywanie zakładów, zakładka Zakłady, Ranking, grupy, Bilans, powiadomienia, systemy skrócone, import i eksport zakładów.
    - Warunki właściciela:
      1. Zakładki wymagające konta są widoczne w menu; po wejściu przyjazny ekran (co daje darmowe konto: zakłady na wszystkich urządzeniach, automatyczne sprawdzanie, ranking, powiadomienia) z przyciskami „Załóż darmowe konto” i „Zaloguj się”. Bez nachalnych okienek.
      2. „Zapisz” u gościa → rejestracja lub logowanie, a po zalogowaniu zestaw zapisuje się automatycznie (nie może zginąć).
      3. Zakłady zapisane na urządzeniu bez konta nie mogą zginąć: informacja, a po założeniu konta lub zalogowaniu propozycja przeniesienia do chmury. Nigdy nie usuwać danych z urządzenia bez zgody użytkownika.
      4. Link `#join=KOD` u gościa: najpierw logowanie lub rejestracja, potem automatyczne dołączenie do grupy.
      5. Zalogowany użytkownik nadal korzysta z aplikacji bez internetu (sesja zapamiętana na urządzeniu).
      6. Podgląd „jako gość” dla właściciela: `?jako=gosc`, tylko na tym urządzeniu (jak `?jako=darmowy`).
      7. Teksty bez presji; wyraźnie, że konto jest darmowe i dlaczego jest potrzebne.
      8. Sprawdzić na Androidzie i iPhonie, różnice opisać.
    - Decyzje właściciela (19.11.2026):
      - A: gość ze starymi zakładami widzi je tylko do odczytu (z wynikami) i może pobrać kopię – wyjątek od „eksport tylko z kontem”.
      - B: zestaw czekający na logowanie dostaje godzinę faktycznego zapisu (nie kliknięcia); gdy minęło losowanie, idzie na następne i aplikacja to mówi.
      - Nie pisać, że zakłady bez konta „nigdy nie zostaną usunięte” (Safari na iPhonie potrafi czyścić dane strony) – zachęcać do „Przenieś na moje konto” albo „Pobierz kopię”.
      - Zestaw czekający na logowanie wygasa po 7 dniach.
      - Zakłady przeniesione z urządzenia nie liczą się do rankingu: identyfikator `dev-…`, a trigger `bets_ranked` (`supabase/etap4_logowanie.sql`) ustawia dla nich `ranked = false`; test `etap4_logowanie_test.sql`.
    - Android / iPhone: na Androidzie link z e-maila otwiera Chrome, który dzieli dane z zainstalowaną aplikacją – czekający zestaw i kod grupy działają od razu. Na iPhonie Safari i aplikacja z ekranu początkowego mają osobne dane: po potwierdzeniu e-maila trzeba wrócić do aplikacji i się zalogować (aplikacja mówi to przy rejestracji). Test na iPhonie – otwarty punkt.
  - **Po kroku 4 – szybsze wyniki w bazie niezależnie od GitHuba (pomysł właściciela 19.11.2026; do oceny i zgody, NIE zaczęte).**
    - Powód: 19.11.2026 wyniki były na mbnet ok. 22:18, a z 16 zaplanowanych nocnych przebiegów automatu GitHub uruchomił tylko 2 (20:50 i 21:47 UTC). Przebieg z 21:47 pobrał wyniki do repozytorium, ale publikacja strony padła po stronie GitHuba („Fetching artifact metadata failed”). Strona i baza dostały wyniki dopiero po ręcznym uruchomieniu automatu (ok. 23:00).
    - Wariant: w noce losowań baza (pg_cron + pg_net, co 10 min) sama pobiera `dl.txt` i `dl_plus.txt` z mbnet i dopisuje nowe losowania. Strona aktualizuje się dalej przez GitHuba.
    - Plusy: wyniki w bazie (ranking, powiadomienia) ok. 10–20 min po publikacji na mbnet, bez zależności od opóźnień i awarii GitHuba; drugie, niezależne źródło dla bazy.
    - Minusy i ryzyka:
      1. Rozjazd z aplikacją: powiadomienie przyjdzie, zanim strona ma wyniki (aplikacja czyta `data/*.json` ze strony), więc Zakłady pokażą jeszcze „czekam na wyniki”. Do rozwiązania razem: aplikacja przy braku wyniku dociąga najnowsze losowania z tabeli `draws` (publiczny odczyt) albo powiadomienia czekają na stronę.
      2. Dwa źródła zapisu do bazy: dziś import ze strony dopisuje tylko nowe numery (`on conflict do nothing`), więc pierwszy zapis wygrywa. Gdyby mbnet podał błąd i go poprawił, baza zostałaby z błędnymi liczbami. Potrzebne: łączenie wyłącznie po numerze losowania (nigdy po dacie – lekcja z 956 usuniętych losowań), import ze strony jako „wersja ostateczna”, który poprawia różniące się liczby i zapisuje to w dzienniku, oraz alarm Strażnika przy różnicy liczb między bazą a stroną.
      3. Poprawność danych z nieszyfrowanego `http`: ktoś po drodze mógłby podmienić treść. Dopisywać tylko losowanie o kolejnym numerze, z datą wt/czw/sob z ostatnich 2 dni i 6 różnymi liczbami 1–49; Lotto i Lotto Plus z tej samej daty.
      4. Więcej zapytań do mbnet (z bazy i z GitHuba, licencja CC0 (patrz zapis o danych mbnet)) – ryzyko blokady adresu Supabase; kilkanaście małych zapytań na noc losowania, tylko do pierwszego sukcesu.
      5. Parsowanie tekstu w SQL jest trudniejsze do przetestowania niż w Pythonie – potrzebny test SQL na przykładowych liniach (także błędnych).
      6. Zmiana bazy i rozliczania (ranking, powiadomienia) – plan, test, zgoda właściciela, wyłącznik awaryjny.
    - Tańsze uzupełnienia – zrobione 20.11.2026: ponowienie nieudanej publikacji strony w automacie oraz import do bazy także z `raw.githubusercontent.com`. Przed decyzją o mbnet ocenić, czy te dwa zabezpieczenia wystarczają (obserwacja kilku nocy losowań).
- **Etap 5** Wydajność przed promocją: ranking, zapis zakładów i synchronizacja przy tysiącach użytkowników.
  - Remisy w rankingu rozstrzygać wskaźnikami na jeden zakład (np. % zakładów z trójką), żeby więcej zakładów nie dawało przewagi.
  - Pomiar 20.11.2026 (test cofany, 1000 fikcyjnych kont): ranking ok. 6 ms na 1000 zakładów – 10 tys. 61 ms, 100 tys. 0,57 s, 200 tys. 1,2 s. Wtedy w bazie: 2 konta, 20 zakładów.
- **Backlog (przed promocją, bez ustalonej kolejności; dopisane 20.11.2026)** – przy każdej zmianie zaktualizować też `privacy.html`:
  - (a) E-maile: przejście z Gmaila na usługę maili transakcyjnych z własną domeną (limit Gmaila ok. 500 dziennie, adres i treść przechodzą przez Google).
  - (b) Biblioteka logowania (`@supabase/supabase-js@2.45.4`) we własnym repozytorium zamiast z jsDelivr (mniej dostawców widzących adres IP, brak zależności od CDN).
  - (c) Usunięcie konta właściciela grupy: przekazanie grupy innemu członkowi zamiast usuwania jej dla wszystkich (dziś kaskada w bazie usuwa grupę).
  - (d) Nowa wersja aplikacji – pasek „Dostępna nowa wersja – Odśwież” (v2.9.5, 22.11.2026; sprawdzone lokalnie zmianą wersji v2.9.5→v2.9.6→v2.9.8). Pasek „Nowa wersja – odśwież” potwierdzony na Androidzie przy publikacji v2.9.5 → v2.9.6 (22.11.2026). iPhone nie sprawdzony.
  - (e) Przed promocją: odpowiedzieć na pytanie, co zachęci do pobrania aplikacji (wygląd, marketing) – uwaga od testera iPhone (22.11.2026).
  - (f) Mapa cieplna w Statystykach przy 320 px jest o 15 px szersza niż ekran (stary problem; zauważone 22.11.2026).
  - (g) ✅ Podgląd hasła (pokaż/ukryj) we wszystkich polach hasła – **v2.9.10** = podgląd hasła + ukryte pole e-mail (gałąź `podglad-hasla`, 23.11.2026). W formularzu „Ustaw nowe hasło” jest ukryte pole e-mail konta dla menedżerów haseł (`TyperHaslo.usernameField`, `autocomplete="username"`, bez `name` – nie jest wysyłane, klasa `.pm-hidden` zamiast `display:none`). Gałąź `otwarte-powiadomienia` (privacy.html, otwarty punkt o funkcji powiadomień) będzie scalana w środę 25.11 jako **v2.9.11**. Zgłoszenie: na Androidzie nie dało się podejrzeć hasła przy zakładaniu konta. Pola: logowanie / nowe konto (`#authForm`) i „Ustaw nowe hasło” (`#pwForm`, także „Zmień hasło”). Wspólny moduł `haslo.js` (`window.TyperHaslo`: `field()` buduje pole z przyciskiem oka, `bind()` obsługuje kliknięcia, `hideAll()` ukrywa po wysłaniu formularza; zmiana zakładki buduje pole od nowa). Przycisk `type="button"`, 44×44 px, ikona SVG w kodzie, `aria-label`/`title` „Pokaż hasło”/„Ukryj hasło”, fokus i kursor zostają w polu; własne oko Edge ukryte. `autocomplete` i `name` bez zmian. Testy: `tests/haslo.test.js`. Otwarty punkt: iPhone (Safari) i prawdziwy telefon z Androidem.
  - (h) ✅ „Co nowego” – zrobione na gałęzi `co-nowego` (24.11.2026, teksty zaakceptowane 24.11.2026, czeka na publikację jako v2.9.12). Więcej → karta `#newsCard` (3 ostatnie wersje, „Pokaż wszystkie”, kontakt z `APP_CONFIG.contactEmail`); okienko `#newsModal` raz po zmianie wersji (`typer.seenVersion`, reguła `TyperZmiany.decide`), nie dla nowych użytkowników, po ekranie 18+, nigdy razem z `#updateBar`. **Plan publikacji (decyzja właściciela 24.11.2026):**
    - środa 25.11: `otwarte-powiadomienia` jako **v2.9.11**;
    - środa 25.11 (zamiast czwartku 26.11 – decyzja właściciela 25.11.2026): `co-nowego` jako **v2.9.12**; punkty 1–5 zrobione na gałęzi 25.11.2026, publikacja dopiero po osobnej zgodzie właściciela:
      1. scalić main do `co-nowego` (zwykłe scalenie, bez rebase i force);
      2. dopisać w `zmiany.js` wpisy 2.9.11 (nowa polityka prywatności, jeden prosty punkt) i 2.9.12 („Nowa sekcja „Co nowego” w zakładce Więcej i link „Napisz do nas””);
      3. dopisać klucz `typer.seenVersion` w nowej `privacy.html`, w części o danych zapisywanych na urządzeniu;
      4. ustawić v2.9.12 w `sw.js`;
      5. uruchomić testy.
  - (i) Stare i nowe pliki pomieszane w cache do 10 min po publikacji (wykryte przy v2.9.12, 25.11.2026; GitHub Pages: max-age=600) – poprawka na gałęzi `sw-bez-pamieci` jako **v2.9.13**: `sw.js` przy instalacji pobiera SHELL z `cache: 'reload'`, a pliki aplikacji z `cache: 'no-cache'`; `data/`, CDN i Supabase bez zmian. Testy: `tests/sw.test.js`. **Plan:** publikacja v2.9.13 w piątek 27.11.2026, po kontroli nocy 26/27.11, za zgodą właściciela.
- **Etap 6** Google Play (aplikacja na Androida przez TWA) i płatności Premium (Play Billing) – dopiero gdy właściciel potwierdzi, że kwestie prawne (znak „Lotto”, reklama gier, licencja na dane – dane mbnet: CC0, rozwiązane 27.11.2026) są zamknięte w osobnym projekcie.
  - Przed monetyzacją: Dodać adres korespondencyjny administratora w privacy.html pkt 1 i w regulaminie §2.
  - Rozważyć dwa poziomy Premium – decyzja razem z cenami. (Kod jest gotowy: poziomy i przypisanie funkcji są w `config.js` – `tiers`, `featureTiers`. Nowy poziom wymaga też nowej wartości `profiles.plan` w bazie.)

### Zasady współpracy z właścicielem
- Przed każdą zmianą zrób commit, żeby można było wrócić.
- Jedna zmiana na raz. Po każdej napisz prostymi słowami po polsku, co zrobiłeś i jak to sprawdzić.
- Zanim zmienisz logikę rozliczania zakładów, rankingu albo bazę danych, opisz plan i poczekaj na zgodę.
- Gdy trzeba coś wykonać w Supabase (SQL Editor, ustawienia), podaj właścicielowi instrukcję krok po kroku: gdzie kliknąć, co wkleić i co powinien zobaczyć.
- Claude Code sam uruchamia w Supabase przez przeglądarkę zapytania tylko do odczytu i testy SQL cofane na końcu. Trwałe zmiany w bazie pokazuje i uruchamia dopiero po zgodzie właściciela. Najpierw zawsze test, potem właściwa zmiana.
- Gdy czegoś nie da się zrobić bez decyzji właściciela, zapytaj, zamiast zgadywać.

### Styl pracy
- Raporty maks. ~10 linii: co zrobiono, wynik, jedno pytanie o decyzję.
- Diff pokazuj tylko na prośbę albo przy zmianach w bazie lub regułach dostępu.
- Do sprawdzania danych używaj jednego zapytania SQL zamiast pobierania wszystkiego kluczem publicznym.
- Po zakończeniu etapu zaktualizuj w CLAUDE.md krótki stan projektu.
- Podział uprawnień:
  - Samodzielnie (bez pytania): odczyt plików; `git status/log/diff/branch/fetch/show`; próbne scalenie bez zapisu (`git merge-tree`); testy JS (`node --test tests/*.test.js`); lokalny serwer podglądu; w SQL Editor zapytania tylko do odczytu i testy SQL, które na końcu cofają wszystkie zmiany (`raise exception 'WYNIK_TESTU …'`); edycja plików aplikacji, ale tylko na gałęzi roboczej (np. przez `git worktree`), nigdy bezpośrednio na main; commit i push na gałęzie robocze.
  - Za zgodą właściciela (po „tak” Claude wykonuje sam): trwałe zmiany w bazie (migracje, RLS, zapis na prawdziwych danych), commit i push na main, scalanie do main, publikacja strony, zmiana gałęzi.
  - Zabronione (robi tylko właściciel): usuwanie plików, lokalne usuwanie gałęzi (`git branch -d/-D`), `git reset`, `git clean`, force push.
  - Usuwanie gałęzi na GitHubie (`git push origin --delete …`): tylko gałęzie w pełni scalone z main (sprawdzić `git branch -r --merged origin/main`) i tylko po zgodzie właściciela. Nigdy `main` ani `last-good` (z `last-good` automat publikuje stronę, gdy testy padną) – w ustawieniach zablokowane.
  - Techniczne zabezpieczenie: `.claude/settings.json` (`permissions`). Ustawienia nie odróżniają commitu na main od commitu na gałęzi roboczej ani nie widzą Supabase w przeglądarce – tam obowiązuje ta zasada. Każdy push na main pyta o zgodę.
