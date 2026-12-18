-- Typer49 – TEST migracji sesje_grupy_v2_9_27.sql. Jedna transakcja BEGIN … ROLLBACK – nic nie zostaje.
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe; potem ROLLBACK.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true; pola "info_..." to odczyt (bez danych osobowych).
-- Istniejące tabele: tylko INSERT fikcyjnych wierszy (auth.users → trigger zakłada profiles, groups, group_members,
-- draws – losowanie nr 999999, bets, auth.sessions, auth.refresh_tokens), bez DROP/TRUNCATE i bez DELETE/UPDATE
-- prawdziwych danych. UPDATE tylko pseudonimów i akceptacji fikcyjnych kont; sessions_cleanup() (obiekt tej migracji)
-- jest wywoływane tylko wtedy, gdy nie ma prawdziwych sesji starszych niż 90 dni (usunie wyłącznie fikcyjne sesje testu).
begin;
-- v2.9.27 (18.12.2026): sesje logowania najdłużej 90 dni od ostatniego użycia, pseudonim w grupie dopiero po akceptacji
-- zasad, drobne poprawki uprawnień z audytu 16.12.2026. Idempotentne – można uruchomić ponownie.
-- Odpowiedź prawna P22 pkt 1 i 2; audyt 2026-12-16 (NISKIE 8, NISKIE 9). Test (cofany): supabase/sesje_grupy_v2_9_27_test.sql.
--  1. sessions_cleanup() + pg_cron „typer-sessions-cleanup” (codziennie 03:47 UTC): usuwa sesje logowania nieużywane
--     od 90 dni – coalesce(refreshed_at, updated_at, created_at) – razem z ich refresh tokenami (auth.refresh_tokens
--     i auth.mfa_amr_claims mają ON DELETE CASCADE do auth.sessions). Konto, profil i zakłady zostają; skutek jak
--     wylogowanie – użytkownik loguje się ponownie. refreshed_at jest bez strefy (UTC), stąd „at time zone 'UTC'”.
--  2. ranking(p_period, p_group) i group_member_list(p_group): innym członkom grupy pseudonim tylko wtedy, gdy jego
--     właściciel zaakceptował zasady grup (profiles.rules_accepted_at); inaczej „Gracz XXXX” (4 pierwsze znaki id),
--     tak jak bez pseudonimu. Własny wiersz (is_me) i nazwy grup bez zmian. Kolejność listy członków liczona
--     z wyświetlanej nazwy (ukryty pseudonim nie wpływa na kolejność).
--  3. profiles: bez REFERENCES i TRIGGER dla authenticated (zostają SELECT i UPDATE(nick)).
--  4. Funkcje triggerów bets_limit, handle_new_user, bets_ranked – bez EXECUTE dla public/anon/authenticated
--     (wywołuje je tylko trigger; EXECUTE nie jest sprawdzane przy uruchomieniu triggera). bet_nums_ok – bez EXECUTE
--     dla public i anon; authenticated zostaje, bo funkcję wywołuje CHECK bets_nums_valid przy zapisie zakładu,
--     a CHECK sprawdza EXECUTE dla roli zapisującej (wynik testu v2.9.27).

-- 1. sesje nieużywane od 90 dni
create or replace function public.sessions_cleanup() returns integer
language plpgsql set search_path = '' as $$
declare n integer;
begin
  delete from auth.sessions s
   where coalesce(s.refreshed_at at time zone 'UTC', s.updated_at, s.created_at) < now() - interval '90 days';
  get diagnostics n = row_count;
  return n;
end $$;
revoke all on function public.sessions_cleanup() from public, anon, authenticated;

do $$ begin
  perform cron.unschedule(jobid) from cron.job where jobname = 'typer-sessions-cleanup';
  perform cron.schedule('typer-sessions-cleanup', '47 3 * * *', $c$select public.sessions_cleanup()$c$);
end $$;

-- 2. pseudonim innym członkom dopiero po akceptacji zasad grup
create or replace function public.ranking(p_period text default 'month', p_group uuid default null)
returns table(pos integer, nick text, is_me boolean, bets integer, avg_hits numeric, best integer, hits3 integer)
language plpgsql stable security definer set search_path = '' as $function$
#variable_conflict use_column
begin
  if auth.uid() is null then raise exception 'Zaloguj się'; end if;
  if p_group is null then raise exception 'Ranking ogólny jest wyłączony – wybierz grupę'; end if;
  if not public.is_group_member(p_group) then
    raise exception 'Nie należysz do tej grupy';
  end if;
  return query
  with agg as (
    select r.user_id, count(*)::int as n, round(avg(r.best), 2) as av, max(r.best)::int as mx,
           (count(*) filter (where r.best >= 3))::int as h3
    from public.bet_results(p_period, p_group, null) r
    group by r.user_id
  )
  select (row_number() over (order by a.av desc, a.mx desc, a.n desc))::int,
         case when p.id = auth.uid() or p.rules_accepted_at is not null
              then coalesce(p.nick, 'Gracz ' || upper(left(p.id::text, 4)))
              else 'Gracz ' || upper(left(p.id::text, 4)) end,
         a.user_id = auth.uid(), a.n, a.av, a.mx, a.h3
  from agg a join public.profiles p on p.id = a.user_id
  order by 1
  limit 100;
end $function$;

create or replace function public.group_member_list(p_group uuid)
returns table(member_id uuid, nick text, is_me boolean)
language plpgsql stable security definer set search_path = '' as $function$
#variable_conflict use_column
begin
  if auth.uid() is null then raise exception 'Zaloguj się'; end if;
  if not public.is_group_member(p_group) then raise exception 'Nie należysz do tej grupy'; end if;
  return query
  select x.uid, x.shown, x.me
  from (
    select m.user_id as uid,
           case when m.user_id = auth.uid() or p.rules_accepted_at is not null
                then coalesce(p.nick, 'Gracz ' || upper(left(m.user_id::text, 4)))
                else 'Gracz ' || upper(left(m.user_id::text, 4)) end as shown,
           m.user_id = auth.uid() as me
    from public.group_members m left join public.profiles p on p.id = m.user_id
    where m.group_id = p_group
  ) x
  order by x.me desc, lower(x.shown), x.uid;
end $function$;

revoke all on function public.ranking(text, uuid) from public, anon;
grant execute on function public.ranking(text, uuid) to authenticated;
revoke all on function public.group_member_list(uuid) from public, anon;
grant execute on function public.group_member_list(uuid) to authenticated;

-- 3. profiles: bez REFERENCES i TRIGGER (audyt NISKIE 8)
revoke references, trigger on public.profiles from authenticated;

-- 4. funkcje triggerów nie są do wołania przez API (audyt NISKIE 9)
revoke execute on function public.bets_limit()      from public, anon, authenticated;
revoke execute on function public.handle_new_user() from public, anon, authenticated;
revoke execute on function public.bets_ranked()     from public, anon, authenticated;
revoke execute on function public.bet_nums_ok(smallint[]) from public, anon;
grant  execute on function public.bet_nums_ok(smallint[]) to authenticated;

select 'OK: v2.9.27 sesje 90 dni, pseudonim po akceptacji zasad, uprawnienia' as wynik;

do $test$
declare
  a uuid := gen_random_uuid();   -- ogląda grupę; pseudonim, bez akceptacji zasad
  b uuid := gen_random_uuid();   -- pseudonim + akceptacja zasad
  c uuid := gen_random_uuid();   -- pseudonim, bez akceptacji (później akceptuje)
  d uuid := gen_random_uuid();   -- akceptacja, bez pseudonimu
  g uuid;
  s_old uuid := gen_random_uuid(); s_new uuid := gen_random_uuid(); s_null uuid := gen_random_uuid();
  n int; real_old int; msg text;
  res jsonb := '{}'::jsonb;
  gc text := 'Gracz ' || upper(left(c::text, 4));
  gd text := 'Gracz ' || upper(left(d::text, 4));
begin
  -- fikcyjne konta (trigger handle_new_user zakłada profile – działa po odebraniu EXECUTE)
  insert into auth.users (id, email, aud, role) values
    (a, 'test-2927-a-' || a || '@example.invalid', 'authenticated', 'authenticated'),
    (b, 'test-2927-b-' || b || '@example.invalid', 'authenticated', 'authenticated'),
    (c, 'test-2927-c-' || c || '@example.invalid', 'authenticated', 'authenticated'),
    (d, 'test-2927-d-' || d || '@example.invalid', 'authenticated', 'authenticated');
  select count(*) into n from public.profiles where id in (a, b, c, d);
  res := res || jsonb_build_object('ok_handle_new_user_profile', n = 4);

  insert into public.groups (name, owner_id) values ('Test 2927', a) returning id into g;
  insert into public.group_members (group_id, user_id, joined_at) values
    (g, a, now() - interval '1 day'), (g, b, now() - interval '1 day'),
    (g, c, now() - interval '1 day'), (g, d, now() - interval '1 day');
  -- fikcyjne przyszłe losowanie (numer 999999), żeby zakłady z testu trafiły do wyników grupy
  insert into public.draws (game, no, draw_date, nums, draw_time)
    values ('lotto', 999999, current_date + 1, '{1,2,3,10,20,30}', now() + interval '1 hour');

  -- pseudonimy, akceptacje i zakłady – każdy jako on sam (rola authenticated: triggery bets_limit i bets_ranked)
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  update public.profiles set nick = 'TestA2927' where id = a;
  insert into public.bets (id, created_at, nums) values ('test-2927-a', now(), '{1,2,3,4,5,6}');
  execute 'reset role';
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  update public.profiles set nick = 'TestB2927' where id = b;
  perform public.accept_group_rules();
  insert into public.bets (id, created_at, nums) values ('test-2927-b', now(), '{1,2,3,4,5,7}');
  execute 'reset role';
  perform set_config('request.jwt.claims', json_build_object('sub', c, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  update public.profiles set nick = 'TestC2927' where id = c;
  insert into public.bets (id, created_at, nums) values ('test-2927-c', now(), '{1,2,3,4,5,8}');
  -- CHECK bets_nums_valid nadal odrzuca złe liczby
  begin insert into public.bets (id, created_at, nums) values ('test-2927-zle', now(), '{1,1,2,3,4,5}');
        res := res || '{"ok_check_zle_liczby_odrzucone": false}';
  exception when check_violation then res := res || '{"ok_check_zle_liczby_odrzucone": true}'; end;
  execute 'reset role';
  perform set_config('request.jwt.claims', json_build_object('sub', d, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  perform public.accept_group_rules();
  insert into public.bets (id, created_at, nums) values ('test-2927-d', now(), '{1,2,3,4,5,9}');
  execute 'reset role';

  select count(*) into n from public.bets where id like 'test-2927-%' and user_id in (a, b, c, d) and ranked;
  res := res || jsonb_build_object('ok_triggery_bets_ranked', n = 4);

  -- wariant „bet_nums_ok bez EXECUTE także dla authenticated” – sprawdzony i cofnięty w podbloku
  begin
    execute 'revoke execute on function public.bet_nums_ok(smallint[]) from authenticated';
    perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
    execute 'set local role authenticated';
    insert into public.bets (id, created_at, nums) values ('test-2927-wariant', now(), '{11,12,13,14,15,16}');
    raise exception 'COFNIJ_WARIANT';
  exception when others then
    msg := sqlerrm;
  end;
  execute 'reset role';
  res := res || jsonb_build_object('info_bet_nums_ok_bez_authenticated', case when msg = 'COFNIJ_WARIANT' then 'zapis działa' else msg end);

  -- ===== widok A: własny pseudonim, B (akceptacja) pseudonim, C (bez akceptacji) „Gracz”, D (bez pseudonimu) „Gracz”
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  res := res || jsonb_build_object(
    'ok_lista_ja_pseudonim',    (select nick from public.group_member_list(g) where member_id = a) = 'TestA2927',
    'ok_lista_b_pseudonim',     (select nick from public.group_member_list(g) where member_id = b) = 'TestB2927',
    'ok_lista_c_gracz',         (select nick from public.group_member_list(g) where member_id = c) = gc,
    'ok_lista_d_gracz',         (select nick from public.group_member_list(g) where member_id = d) = gd,
    'ok_lista_ja_pierwszy',     (select member_id from public.group_member_list(g) limit 1) = a,
    'ok_lista_bez_TestC',       not exists (select 1 from public.group_member_list(g) where nick like '%TestC%'),
    'ok_ranking_ja_pseudonim',  exists (select 1 from public.ranking('all', g) where is_me and nick = 'TestA2927'),
    'ok_ranking_b_pseudonim',   exists (select 1 from public.ranking('all', g) where nick = 'TestB2927'),
    'ok_ranking_c_gracz',       exists (select 1 from public.ranking('all', g) where nick = gc),
    'ok_ranking_d_gracz',       exists (select 1 from public.ranking('all', g) where nick = gd),
    'ok_ranking_4_osoby',       (select count(*) from public.ranking('all', g)) = 4,
    'ok_ranking_bez_TestC',     not exists (select 1 from public.ranking('all', g) where nick like '%TestC%'));
  execute 'reset role';

  -- ===== widok C przed akceptacją: własny pseudonim widzi; potem akceptuje
  perform set_config('request.jwt.claims', json_build_object('sub', c, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  res := res || jsonb_build_object(
    'ok_c_widzi_swoj_pseudonim', (select nick from public.group_member_list(g) where is_me) = 'TestC2927',
    'ok_c_widzi_a_jako_gracz',   (select nick from public.group_member_list(g) where member_id = a) = 'Gracz ' || upper(left(a::text, 4)));
  perform public.accept_group_rules();
  execute 'reset role';

  -- ===== widok A po akceptacji C: pseudonim C widoczny
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  res := res || jsonb_build_object(
    'ok_po_akceptacji_lista',   (select nick from public.group_member_list(g) where member_id = c) = 'TestC2927',
    'ok_po_akceptacji_ranking', exists (select 1 from public.ranking('all', g) where nick = 'TestC2927'),
    'ok_nazwa_grupy_bez_zmian', (select name from public.groups where id = g) = 'Test 2927');
  execute 'reset role';

  -- ===== uprawnienia
  res := res || jsonb_build_object(
    'ok_profiles_bez_references_trigger', not has_table_privilege('authenticated', 'public.profiles', 'REFERENCES')
                                          and not has_table_privilege('authenticated', 'public.profiles', 'TRIGGER'),
    'ok_profiles_select_update_nick',     has_table_privilege('authenticated', 'public.profiles', 'SELECT')
                                          and has_column_privilege('authenticated', 'public.profiles', 'nick', 'UPDATE'),
    'ok_triggery_bez_execute',            not has_function_privilege('anon', 'public.bets_limit()', 'EXECUTE')
                                          and not has_function_privilege('authenticated', 'public.bets_limit()', 'EXECUTE')
                                          and not has_function_privilege('anon', 'public.handle_new_user()', 'EXECUTE')
                                          and not has_function_privilege('authenticated', 'public.handle_new_user()', 'EXECUTE')
                                          and not has_function_privilege('anon', 'public.bets_ranked()', 'EXECUTE')
                                          and not has_function_privilege('authenticated', 'public.bets_ranked()', 'EXECUTE')
                                          and not has_function_privilege('anon', 'public.bet_nums_ok(smallint[])', 'EXECUTE'),
    'ok_service_role_zostaje',            has_function_privilege('service_role', 'public.bets_limit()', 'EXECUTE'),
    'ok_sessions_cleanup_tylko_admin',    not has_function_privilege('anon', 'public.sessions_cleanup()', 'EXECUTE')
                                          and not has_function_privilege('authenticated', 'public.sessions_cleanup()', 'EXECUTE'),
    'ok_ranking_anon_brak',               not has_function_privilege('anon', 'public.ranking(text,uuid)', 'EXECUTE')
                                          and not has_function_privilege('anon', 'public.group_member_list(uuid)', 'EXECUTE'));

  -- ===== sesje: fikcyjne sesje konta A (stara, świeża, stara bez refreshed_at) + refresh tokeny
  insert into auth.sessions (id, user_id, created_at, updated_at, refreshed_at) values
    (s_old,  a, now() - interval '120 days', now() - interval '91 days', (now() - interval '91 days') at time zone 'UTC'),
    (s_new,  a, now() - interval '120 days', now() - interval '1 day',   (now() - interval '1 day') at time zone 'UTC'),
    (s_null, a, now() - interval '95 days',  now() - interval '95 days', null);
  insert into auth.refresh_tokens (token, user_id, revoked, created_at, updated_at, session_id) values
    ('test2927old' || a, a::text, false, now() - interval '91 days', now() - interval '91 days', s_old),
    ('test2927new' || a, a::text, false, now() - interval '1 day',   now() - interval '1 day',   s_new);
  select count(*) into real_old from auth.sessions s
   where coalesce(s.refreshed_at at time zone 'UTC', s.updated_at, s.created_at) < now() - interval '90 days'
     and s.user_id not in (a, b, c, d);
  res := res || jsonb_build_object('info_prawdziwe_do_usuniecia', real_old);
  if real_old = 0 then   -- funkcja uruchamiana tylko, gdy usunie wyłącznie fikcyjne sesje testu
    n := public.sessions_cleanup();
    res := res || jsonb_build_object(
      'ok_cleanup_usunal_2', n = 2,
      'ok_stara_usunieta',   not exists (select 1 from auth.sessions where id in (s_old, s_null)),
      'ok_swieza_zostaje',   exists (select 1 from auth.sessions where id = s_new),
      'ok_token_starej_usuniety', not exists (select 1 from auth.refresh_tokens where session_id = s_old or token = 'test2927old' || a),
      'ok_token_swiezej_zostaje', exists (select 1 from auth.refresh_tokens where session_id = s_new),
      'ok_konto_profil_zaklad_zostaja', exists (select 1 from auth.users where id = a)
                                        and exists (select 1 from public.profiles where id = a and nick = 'TestA2927')
                                        and exists (select 1 from public.bets where user_id = a and id = 'test-2927-a'));
  else
    res := res || '{"ok_cleanup_pominiety_sa_prawdziwe_stare_sesje": false}';
  end if;
  res := res || jsonb_build_object('ok_cron', exists (select 1 from cron.job where jobname = 'typer-sessions-cleanup'
                                    and schedule = '47 3 * * *' and command = 'select public.sessions_cleanup()' and active));
  raise exception 'WYNIK_TESTU %', res;
end $test$;
rollback;
