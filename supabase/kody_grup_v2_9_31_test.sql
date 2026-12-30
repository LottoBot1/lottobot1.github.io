-- Typer49 – TEST migracji kody_grup_v2_9_31.sql. Jedna transakcja BEGIN … ROLLBACK – nic nie zostaje.
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe; potem ROLLBACK.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true; pola "info_..." to odczyt (bez danych osobowych).
-- Między liniami „MIGRACJA” jest dokładna treść migracji (pilnuje tego tests/kody.test.js).
-- Prawdziwe dane: bez DELETE i bez zmian wartości; UPDATE tylko licznika prób fikcyjnych kont testu.
begin;
-- >>> MIGRACJA
-- v2.9.31 (30.12.2026): dłuższe kody grup i limit nieudanych prób dołączenia. Idempotentne – można uruchomić ponownie.
-- Audyt 2026-12-16 (ŚREDNIE 6), odpowiedź prawna P27 pkt 4. Test (cofany): supabase/kody_grup_v2_9_31_test.sql.
--  1. new_invite_code(): 12 znaków z 32-znakowego alfabetu bez 0, 1, I, O (60 bitów, generator kryptograficzny
--     pgcrypto) – domyślna wartość groups.invite_code. Istniejące kody zostają bez zmian i działają dalej.
--  2. profiles.join_fails i join_fails_until: licznik nieudanych prób przy koncie. Bez adresu IP, bez wpisanych kodów
--     i bez osobnej tabeli. Licznik wygasa godzinę po pierwszej nieudanej próbie, a po 10. próbie – godzinę po niej.
--     Wygasły licznik zeruje cron „typer-join-fails-cleanup” (co godzinę, minuta 23), więc wartości zostają w bazie
--     najwyżej ok. 2 godziny od ostatniej nieudanej próby (ok. 3 od pierwszej). Usunięcie konta usuwa je razem z profilem.
--  3. join_group(): zły kod i blokada NIE rzucają wyjątku – wyjątek cofnąłby też zapis licznika. Funkcja zwraca
--     {"code":"P0001","message":…} i ustawia status 400 (PostgREST: response.status), czyli dokładnie taką odpowiedź,
--     jaką aplikacja dostawała dotąd przy „raise exception” – v2.9.30 i starsze pokazują komunikat bez zmian.
--     Sukces: id grupy (tekst JSON), jak dotąd. „for update” na wierszu profilu ustawia próby równoległe jednego konta
--     w kolejkę. Poprawny kod ani link do własnej grupy nie zwiększają licznika; poprawny kod też go nie zeruje
--     (inaczej kod własnej grupy pozwalałby zgadywać bez końca).
--  4. profiles: SELECT dla authenticated tylko na kolumnach, których używa aplikacja (dotąd na całej tabeli) – licznika
--     nie widać przez API. UPDATE bez zmian: tylko nick. Nowa kolumna widoczna dla aplikacji = nowy GRANT SELECT.

-- 1. kody
create or replace function public.new_invite_code() returns text
language sql volatile set search_path = '' as $$
  with r as materialized (select extensions.gen_random_bytes(12) as b)
  select string_agg(substr('23456789ABCDEFGHJKLMNPQRSTUVWXYZ', (get_byte(r.b, i) & 31) + 1, 1), '' order by i)
  from r, generate_series(0, 11) as i;
$$;
revoke all on function public.new_invite_code() from public, anon, authenticated;
alter table public.groups alter column invite_code set default public.new_invite_code();

-- 2. licznik przy koncie
alter table public.profiles add column if not exists join_fails smallint not null default 0;
alter table public.profiles add column if not exists join_fails_until timestamptz;

do $$ begin
  perform cron.unschedule(jobid) from cron.job where jobname = 'typer-join-fails-cleanup';
  perform cron.schedule('typer-join-fails-cleanup', '23 * * * *',
    $c$update public.profiles set join_fails = 0, join_fails_until = null where join_fails_until <= now()$c$);
end $$;

-- 3. dołączanie (zmiana typu wyniku uuid → jsonb wymaga drop + create)
drop function if exists public.join_group(text);
create function public.join_group(p_code text) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  c_limit constant int      := 10;        -- nieudanych prób na konto…
  c_time  constant interval := '1 hour';  -- …w tym czasie; tyle samo trwa blokada
  me    uuid := auth.uid();
  gid   uuid;
  fails int;
  until timestamptz;
  msg   text;
begin
  if me is null then raise exception 'Zaloguj się'; end if;

  -- blokada wiersza: równoległe próby tego samego konta czekają na siebie i widzą aktualny licznik
  select p.join_fails, p.join_fails_until into fails, until from public.profiles p where p.id = me for update;
  if not found then raise exception 'Brak profilu – zaloguj się ponownie'; end if;
  if until is null or until <= now() then fails := 0; until := null; end if;   -- licznik wygasł

  select g.id into gid from public.groups g where g.invite_code = upper(btrim(p_code));

  -- link do grupy, w której już jestem: zawsze działa i niczego nie liczy
  if gid is not null and exists (select 1 from public.group_members m where m.group_id = gid and m.user_id = me) then
    return to_jsonb(gid);
  end if;

  if fails >= c_limit then
    msg := 'Za dużo nieudanych prób dołączenia do grupy.';          -- także przy poprawnym kodzie (nie zdradzamy, że istnieje)
  elsif gid is null then
    fails := fails + 1;
    if fails = 1 or fails >= c_limit then until := now() + c_time; end if;
    update public.profiles set join_fails = fails, join_fails_until = until where id = me;
    msg := 'Nie ma grupy o takim kodzie.';
    if fails >= c_limit then msg := msg || ' Za dużo nieudanych prób.'; end if;
  end if;
  if msg is not null then
    if fails >= c_limit then
      msg := msg || ' Spróbuj ponownie za ' || greatest(1, ceil(extract(epoch from until - now()) / 60))::int || ' min.';
    end if;
    perform set_config('response.status', '400', true);
    return jsonb_build_object('code', 'P0001', 'message', msg, 'details', null, 'hint', null);
  end if;

  if (select count(*) from public.group_members where group_id = gid) >= 50 then
    raise exception 'Grupa jest pełna (max 50 osób)';
  end if;
  if (select count(*) from public.group_members where user_id = me) >= 20 then
    raise exception 'Możesz należeć do maksymalnie 20 grup';
  end if;
  insert into public.group_members (group_id, user_id) values (gid, me) on conflict do nothing;
  return to_jsonb(gid);
end $$;
revoke all on function public.join_group(text) from public, anon;
grant execute on function public.join_group(text) to authenticated;

-- 4. licznika nie widać przez API
revoke select on public.profiles from authenticated;
grant select (id, nick, created_at, plan, premium_until, rules_accepted_at) on public.profiles to authenticated;

notify pgrst, 'reload schema';
select 'OK: v2.9.31 kody grup 12 znaków, limit prób dołączenia' as wynik;
-- <<< MIGRACJA

do $test$
declare
  a uuid := gen_random_uuid();   -- właściciel grupy
  b uuid := gen_random_uuid();   -- dołącza i myli kody
  c uuid := gen_random_uuid();   -- konto do limitów 50 osób i 20 grup
  g uuid; g2 uuid; g3 uuid; code text; code2 text; code3 text;
  r jsonb; f int; f2 int; u timestamptz; u2 timestamptz; n int; ok boolean; st text; row_a record;
  res jsonb := '{}'::jsonb;
begin
  insert into auth.users (id, email, aud, role) values
    (a, 'test-2931-a-' || a || '@example.invalid', 'authenticated', 'authenticated'),
    (b, 'test-2931-b-' || b || '@example.invalid', 'authenticated', 'authenticated'),
    (c, 'test-2931-c-' || c || '@example.invalid', 'authenticated', 'authenticated');

  -- ===== kody
  select count(*), count(distinct k) into n, f from (select public.new_invite_code() as k from generate_series(1, 2000)) x;
  res := res || jsonb_build_object('ok_kody_rozne', n = 2000 and f = 2000);
  select bool_and(k ~ '^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}$') into ok
    from (select public.new_invite_code() as k from generate_series(1, 2000)) x;
  res := res || jsonb_build_object('ok_kody_12_znakow_bez_01IO', ok);
  select count(distinct ch) into n from (select public.new_invite_code() as k from generate_series(1, 2000)) x,
    lateral regexp_split_to_table(x.k, '') as ch;
  res := res || jsonb_build_object('ok_kody_caly_alfabet', n = 32);
  res := res || jsonb_build_object('info_grupy_przed_testem', (select count(*) from public.groups),
                                   'ok_stare_kody_bez_zmian', (select bool_and(length(invite_code) = 8) from public.groups));

  -- A zakłada grupę jak aplikacja (create_group), druga grupa ze starym, 8-znakowym kodem
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  g := public.create_group('Test 2931');
  select x.invite_code into code from public.my_groups() x where x.id = g;
  res := res || jsonb_build_object('ok_nowa_grupa_kod_12', length(code) = 12);
  begin perform public.new_invite_code(); res := res || '{"ok_generator_nie_do_wolania": false}';
  exception when insufficient_privilege then res := res || '{"ok_generator_nie_do_wolania": true}'; end;
  execute 'reset role';
  code2 := upper(substr(md5(gen_random_uuid()::text), 1, 8));
  insert into public.groups (name, owner_id, invite_code) values ('Test 2931 stary', a, code2) returning id into g2;
  insert into public.group_members (group_id, user_id) values (g2, a);
  insert into public.groups (name, owner_id) values ('Test 2931 trzecia', a) returning id, invite_code into g3, code3;
  insert into public.group_members (group_id, user_id) values (g3, a);

  -- ===== B: poprawne kody nie liczą się jako nieudane
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  perform set_config('response.status', '', true);
  execute 'set local role authenticated';
  r := public.join_group('  ' || lower(code) || ' ');
  execute 'reset role';
  res := res || jsonb_build_object('ok_nowy_kod_id_grupy_jako_tekst', jsonb_typeof(r) = 'string' and r #>> '{}' = g::text,
    'ok_sukces_bez_statusu_bledu', coalesce(current_setting('response.status', true), '') = '',
    'ok_nowy_kod_dolacza', exists (select 1 from public.group_members where group_id = g and user_id = b));
  execute 'set local role authenticated';
  r := public.join_group(code);                                    -- ponowne otwarcie linku do własnej grupy
  r := public.join_group(code2);                                   -- stary kod
  execute 'reset role';
  select join_fails, join_fails_until into f, u from public.profiles where id = b;
  res := res || jsonb_build_object('ok_stary_kod_dolacza', r #>> '{}' = g2::text
      and exists (select 1 from public.group_members where group_id = g2 and user_id = b),
    'ok_poprawne_kody_nie_licza_sie', f = 0 and u is null);

  -- ===== (a) nieudana próba: wynik bez wyjątku, status 400, licznik zapisany
  execute 'set local role authenticated';
  r := public.join_group('ZZZZZZZZ');
  execute 'reset role';
  select join_fails, join_fails_until into f, u from public.profiles where id = b;
  res := res || jsonb_build_object('ok_zly_kod_komunikat', r ->> 'message' = 'Nie ma grupy o takim kodzie.' and r ->> 'code' = 'P0001',
    'ok_zly_kod_status_400', current_setting('response.status', true) = '400',
    'ok_licznik_1_na_godzine', f = 1 and u = now() + interval '1 hour');
  -- dowód, dlaczego bez wyjątku: ta sama zmiana licznika zakończona „raise exception” znika
  begin
    update public.profiles set join_fails = 7 where id = b;
    raise exception 'Nie ma grupy o takim kodzie';
  exception when raise_exception then null; end;
  select join_fails into f from public.profiles where id = b;
  res := res || jsonb_build_object('ok_dowod_wyjatek_cofa_licznik', f = 1);

  -- ===== poprawny kod nie zeruje licznika (inaczej limit dałoby się obejść kodem własnej grupy)
  execute 'set local role authenticated';
  for i in 2..9 loop r := public.join_group('ZZZZZZZ' || i); end loop;
  perform public.join_group(code);
  execute 'reset role';
  select join_fails into f from public.profiles where id = b;
  res := res || jsonb_build_object('ok_licznik_9_i_bez_zerowania', f = 9, 'ok_dziewiata_bez_blokady', r ->> 'message' = 'Nie ma grupy o takim kodzie.');

  -- ===== 10. próba = blokada na godzinę; w blokadzie nie działa nawet poprawny kod, licznik i czas stoją
  update public.profiles set join_fails_until = now() + interval '1 minute' where id = b;   -- koniec okna: blokada i tak na pełną godzinę
  execute 'set local role authenticated';
  r := public.join_group('ZZZZZZZZ');
  execute 'reset role';
  select join_fails, join_fails_until into f, u from public.profiles where id = b;
  res := res || jsonb_build_object('ok_dziesiata_blokuje', f = 10 and u = now() + interval '1 hour'
      and r ->> 'message' = 'Nie ma grupy o takim kodzie. Za dużo nieudanych prób. Spróbuj ponownie za 60 min.',
    'info_komunikat_10', r ->> 'message');
  execute 'set local role authenticated';
  r := public.join_group(code3);
  execute 'reset role';
  select join_fails, join_fails_until into f2, u2 from public.profiles where id = b;
  res := res || jsonb_build_object('ok_blokada_takze_poprawny_kod', r ->> 'message' = 'Za dużo nieudanych prób dołączenia do grupy. Spróbuj ponownie za 60 min.'
      and not exists (select 1 from public.group_members where group_id = g3 and user_id = b),
    'ok_blokada_nie_przedluza_sie', f2 = 10 and u2 = u, 'info_komunikat_blokady', r ->> 'message');
  execute 'set local role authenticated';
  r := public.join_group(code);
  execute 'reset role';
  res := res || jsonb_build_object('ok_link_wlasnej_grupy_dziala_w_blokadzie', r #>> '{}' = g::text);

  -- ===== użytkownik nie widzi i nie zmieni licznika; reszta profilu jak w aplikacji
  execute 'set local role authenticated';
  begin perform join_fails from public.profiles where id = b; res := res || '{"ok_brak_odczytu_licznika": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_odczytu_licznika": true}'; end;
  begin perform join_fails_until from public.profiles where id = b; res := res || '{"ok_brak_odczytu_czasu": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_odczytu_czasu": true}'; end;
  begin perform 1 from public.profiles where join_fails > 0; res := res || '{"ok_brak_filtrowania_po_liczniku": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_filtrowania_po_liczniku": true}'; end;
  begin execute 'select * from public.profiles'; res := res || '{"ok_brak_select_gwiazdka": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_select_gwiazdka": true}'; end;
  begin update public.profiles set join_fails = 0 where id = b; res := res || '{"ok_brak_zerowania": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_zerowania": true}'; end;
  begin update public.profiles set join_fails_until = null where id = b; res := res || '{"ok_brak_zmiany_czasu": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_zmiany_czasu": true}'; end;
  select nick, created_at, plan, premium_until, rules_accepted_at into row_a from public.profiles where id = b;
  res := res || jsonb_build_object('ok_profil_jak_w_aplikacji', row_a.plan = 'free');
  update public.profiles set nick = 'Test2931b' where id = b;
  get diagnostics n = row_count;
  res := res || jsonb_build_object('ok_zmiana_pseudonimu', n = 1, 'ok_akceptacja_zasad', public.accept_group_rules() is not null);
  execute 'reset role';
  -- inni członkowie: funkcje grup nie zwracają licznika
  res := res || jsonb_build_object('ok_inni_nie_widza_licznika', not exists (
    select 1 from pg_proc p join pg_namespace s on s.oid = p.pronamespace
    where s.nspname = 'public' and p.prosrc ilike '%join_fails%' and p.proname <> 'join_group'));

  -- ===== po godzinie: licznik wygasa, kod działa; sprzątanie z crona zeruje tylko wygasłe
  update public.profiles set join_fails_until = now() - interval '1 second' where id = b;
  execute 'set local role authenticated';
  r := public.join_group(code3);
  execute 'reset role';
  res := res || jsonb_build_object('ok_po_blokadzie_dolacza', r #>> '{}' = g3::text);
  execute 'set local role authenticated';
  r := public.join_group('ZZZZZZZZ');
  execute 'reset role';
  select join_fails into f from public.profiles where id = b;
  res := res || jsonb_build_object('ok_po_blokadzie_liczy_od_1', f = 1);
  update public.profiles set join_fails = 4, join_fails_until = now() - interval '1 second' where id = a;
  select command into st from cron.job where jobname = 'typer-join-fails-cleanup' and schedule = '23 * * * *' and active;
  res := res || jsonb_build_object('ok_cron', st is not null);
  execute st;
  res := res || jsonb_build_object(
    'ok_cron_zeruje_wygasle', (select join_fails = 0 and join_fails_until is null from public.profiles where id = a),
    'ok_cron_zostawia_trwajace', (select join_fails = 1 and join_fails_until is not null from public.profiles where id = b));

  -- ===== limity 50 osób i 20 grup: dalej wyjątek, licznik bez zmian
  insert into auth.users (id, email, aud, role)
    select x, 'test-2931-x-' || x || '@example.invalid', 'authenticated', 'authenticated' from (select gen_random_uuid() as x from generate_series(1, 48)) y;
  insert into public.group_members (group_id, user_id)
    select g, id from auth.users where email like 'test-2931-x-%@example.invalid';
  select count(*) into n from public.group_members where group_id = g;   -- A + B + 48
  perform set_config('request.jwt.claims', json_build_object('sub', c, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin perform public.join_group(code); res := res || '{"ok_limit_50": false}';
  exception when raise_exception then res := res || jsonb_build_object('ok_limit_50', n = 50 and sqlerrm like 'Grupa jest pełna%'); end;
  execute 'reset role';
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  r := public.join_group(code);                                    -- członek pełnej grupy otwiera swój link
  execute 'reset role';
  res := res || jsonb_build_object('ok_czlonek_pelnej_grupy', r #>> '{}' = g::text);
  for i in 1..20 loop
    insert into public.groups (name, owner_id) values ('Test 2931 L' || i, a) returning id into g3;
    insert into public.group_members (group_id, user_id) values (g3, c);
  end loop;
  perform set_config('request.jwt.claims', json_build_object('sub', c, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin perform public.join_group(code2); res := res || '{"ok_limit_20": false}';
  exception when raise_exception then res := res || jsonb_build_object('ok_limit_20', sqlerrm like 'Możesz należeć%'); end;
  execute 'reset role';
  select join_fails into f from public.profiles where id = c;
  res := res || jsonb_build_object('ok_limity_nie_licza_prob', f = 0);

  -- ===== uprawnienia, blokada wiersza (próby równoległe), brak konta
  res := res || jsonb_build_object(
    'ok_anon_bez_dostepu', not has_function_privilege('anon', 'public.join_group(text)', 'EXECUTE')
      and not has_table_privilege('anon', 'public.profiles', 'SELECT') and not has_any_column_privilege('anon', 'public.profiles', 'SELECT'),
    'ok_authenticated_moze_dolaczyc', has_function_privilege('authenticated', 'public.join_group(text)', 'EXECUTE'),
    'ok_update_tylko_nick', (select array_agg(attname::text) = array['nick'] from pg_attribute where attrelid = 'public.profiles'::regclass
      and attnum > 0 and not attisdropped and has_column_privilege('authenticated', attrelid, attnum, 'UPDATE')),
    'ok_select_szesc_kolumn', (select array_agg(attname::text order by attname::text) = array['created_at', 'id', 'nick', 'plan', 'premium_until', 'rules_accepted_at']
      from pg_attribute where attrelid = 'public.profiles'::regclass
      and attnum > 0 and not attisdropped and has_column_privilege('authenticated', attrelid, attnum, 'SELECT')),
    'ok_blokada_wiersza_przed_odczytem', (select prosrc ~ 'join_fails_until into fails, until from public\.profiles p where p\.id = me for update'
      from pg_proc where oid = 'public.join_group(text)'::regprocedure),
    'ok_read_committed', current_setting('default_transaction_isolation') = 'read committed');
  perform set_config('request.jwt.claims', json_build_object('role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin perform public.join_group(code); res := res || '{"ok_bez_konta_odmowa": false}';
  exception when raise_exception then res := res || jsonb_build_object('ok_bez_konta_odmowa', sqlerrm = 'Zaloguj się'); end;
  execute 'reset role';

  raise exception 'WYNIK_TESTU %', res || jsonb_build_object('WSZYSTKIE_OK',
    (select bool_and(coalesce(value = 'true'::jsonb, false)) from jsonb_each(res) where key like 'ok\_%'));
end $test$;
rollback;
