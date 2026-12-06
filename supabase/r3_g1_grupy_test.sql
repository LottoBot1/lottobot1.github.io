-- Typer49 – TEST migracji r3_g1_grupy.sql (R3 + G1). Nic nie zostawia – wszystko jest cofane.
-- Uruchom PRZED r3_g1_grupy.sql. Środek pliku to kopia r3_g1_grupy.sql (bez begin/commit).
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe: błąd cofa wszystkie zmiany testu.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true.
-- Losowania użyte w teście (są w bazie): Lotto 01.12, 03.12, 05.12.2026, 22:00 czasu polskiego.
do $test$
declare
  a   uuid := gen_random_uuid();   -- właściciel grupy, w grupie od 01.11.2026
  b   uuid := gen_random_uuid();   -- członek, dołącza 02.12.2026 12:00
  g   uuid;
  code text;
  all_before text; all_after text;
  ms_before jsonb; ms_after jsonb;
  rk  jsonb;
  n   int;
  res jsonb := '{}'::jsonb;
begin
  insert into auth.users (id, email, aud, role) values
    (a, 'test-g1-a-' || a || '@example.invalid', 'authenticated', 'authenticated'),
    (b, 'test-g1-b-' || b || '@example.invalid', 'authenticated', 'authenticated');
  update public.profiles set nick = 'tG1_' || left(replace(id::text, '-', ''), 8) where id in (a, b);
  insert into public.groups (name, owner_id) values ('Test G1', a) returning id, invite_code into g, code;
  insert into public.group_members (group_id, user_id, joined_at) values
    (g, a, '2026-11-01 12:00+01'),
    (g, b, '2026-12-02 12:00+01');
  alter table public.bets disable trigger bets_ranked_trg;
  insert into public.bets (user_id, id, created_at, nums, method, plus, played, ranked) values
    (a, 'test-g1-a1', '2026-11-30 12:00+01', '{8,12,37,1,2,3}',    'manual', false, true, true),  -- losowanie 01.12 (a już w grupie)
    (b, 'test-g1-b1', '2026-11-30 12:00+01', '{8,12,37,41,2,3}',   'manual', false, true, true),  -- losowanie 01.12 – PRZED dołączeniem b
    (b, 'test-g1-b2', '2026-12-02 13:00+01', '{10,28,30,4,5,6}',   'manual', false, true, true),  -- losowanie 03.12 – po dołączeniu b
    (b, 'test-g1-b3', '2026-12-04 13:00+01', '{1,13,15,29,7,9}',   'manual', false, true, true);  -- losowanie 05.12
  alter table public.bets enable trigger bets_ranked_trg;

  -- (c) stan PRZED: wszystkie wyniki bez grupy (prawdziwe i testowe) + my_stats b
  select md5(coalesce(string_agg(r.user_id::text || ':' || r.best, ',' order by r.user_id, r.best), ''))
    into all_before from public.bet_results('all', null, null) r;
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  select coalesce(jsonb_agg(to_jsonb(s)), '[]') into ms_before from (select * from public.my_stats('all') union all select * from public.my_stats('month')) s;
  execute 'reset role';

  execute $ddl$
alter table public.profiles drop column if exists public_ranking;

revoke insert, delete, truncate on public.profiles from authenticated;

create or replace function public.bet_results(p_period text, p_group uuid, p_user uuid)
 returns table(user_id uuid, best integer)
 language sql
 stable security definer
 set search_path to ''
as $function$
  select b.user_id,
         greatest(
           (select count(*) from unnest(b.nums) x where x = any (dl.nums)),
           coalesce((select count(*) from unnest(b.nums) x where x = any (dp.nums)), 0)
         )::int
  from public.bets b
  cross join lateral (
    select d.draw_date, d.draw_time, d.nums from public.draws d
    where d.game = 'lotto' and d.draw_time > b.created_at
    order by d.draw_time limit 1
  ) dl
  left join lateral (
    select d.nums from public.draws d
    where b.plus and d.game = 'lottoplus' and d.draw_date = dl.draw_date limit 1
  ) dp on true
  where b.ranked
    and (p_user is null or b.user_id = p_user)
    -- G1: w grupie tylko losowania po dołączeniu tego członka
    and (p_group is null or exists (
          select 1 from public.group_members gm
          where gm.group_id = p_group and gm.user_id = b.user_id and dl.draw_time > gm.joined_at))
    and dl.draw_date >= case p_period when 'week' then current_date - 7
                                      when 'month' then current_date - 30
                                      else date '1900-01-01' end;
$function$;

revoke all on function public.bet_results(text, uuid, uuid) from public, anon, authenticated;
  $ddl$;

  -- (a) b: zakład z losowania 01.12 (przed dołączeniem) się nie liczy; 03.12 i 05.12 – liczą się. a: liczy się 01.12.
  res := res || jsonb_build_object(
    'ok_a_b_bez_sprzed_dolaczenia', (select count(*) from public.bet_results('all', g, b)) = 2,
    'ok_a_b_najlepszy_4',           (select max(best) from public.bet_results('all', g, b)) = 4,   -- b3: 1,13,15,29 z 05.12
    'ok_a_a_liczy_sie',             (select count(*) from public.bet_results('all', g, a)) = 1);
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  select coalesce(jsonb_agg(to_jsonb(r) order by r.pos), '[]') into rk from public.ranking('all', g) r;
  execute 'reset role';
  res := res || jsonb_build_object(
    'ok_a_ranking_b_2_zaklady', exists (select 1 from jsonb_array_elements(rk) e where (e->>'is_me')::boolean = false and (e->>'bets')::int = 2),
    'a_ranking', rk);

  -- (b) b wychodzi z grupy (sam, jak w aplikacji) i dołącza ponownie kodem → liczenie od nowa (od teraz: 0 zakładów)
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  delete from public.group_members where group_id = g and user_id = b;
  get diagnostics n = row_count;
  perform public.join_group(code);
  execute 'reset role';
  res := res || jsonb_build_object(
    'ok_b_wyjscie', n = 1,
    'ok_b_nowy_joined_at', (select joined_at > now() - interval '1 minute' from public.group_members where group_id = g and user_id = b),
    'ok_b_od_nowa_0', (select count(*) from public.bet_results('all', g, b)) = 0);
  -- to samo z datą ponownego dołączenia 04.12 12:00 → liczy się tylko b3 (losowanie 05.12)
  update public.group_members set joined_at = '2026-12-04 12:00+01' where group_id = g and user_id = b;
  res := res || jsonb_build_object(
    'ok_b_od_04_12_tylko_b3', (select count(*) = 1 and max(best) = 4 from public.bet_results('all', g, b)));

  -- (c) wyniki bez grupy i my_stats identyczne przed i po
  select md5(coalesce(string_agg(r.user_id::text || ':' || r.best, ',' order by r.user_id, r.best), ''))
    into all_after from public.bet_results('all', null, null) r;
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  select coalesce(jsonb_agg(to_jsonb(s)), '[]') into ms_after from (select * from public.my_stats('all') union all select * from public.my_stats('month')) s;
  execute 'reset role';
  res := res || jsonb_build_object(
    'ok_c_bez_grupy_identyczne', all_before = all_after,
    'ok_c_my_stats_identyczne', ms_before = ms_after,
    'c_my_stats', ms_after);

  -- (d) ranking(…, null) → nadal odmowa
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin
    perform * from public.ranking('all', null);
    res := res || jsonb_build_object('ok_d_null_odmowa', false);
  exception when others then
    res := res || jsonb_build_object('ok_d_null_odmowa', sqlerrm like 'Ranking ogólny jest wyłączony%');
  end;

  -- (e) kolumny brak, UPDATE nick działa, INSERT/DELETE na profiles odrzucone (brak uprawnienia)
  update public.profiles set nick = 'tG1_nowy' where id = a;
  get diagnostics n = row_count;
  res := res || jsonb_build_object('ok_e_nick_zmieniony', n = 1 and (select nick from public.profiles where id = a) = 'tG1_nowy');
  begin
    insert into public.profiles (id) values (gen_random_uuid());
    res := res || jsonb_build_object('ok_e_insert_odrzucony', false);
  exception when insufficient_privilege then
    res := res || jsonb_build_object('ok_e_insert_odrzucony', sqlerrm like 'permission denied%', 'e_insert', sqlerrm);
  end;
  begin
    delete from public.profiles where id = a;
    res := res || jsonb_build_object('ok_e_delete_odrzucony', false);
  exception when insufficient_privilege then
    res := res || jsonb_build_object('ok_e_delete_odrzucony', sqlerrm like 'permission denied%', 'e_delete', sqlerrm);
  end;
  execute 'reset role';
  res := res || jsonb_build_object(
    'ok_e_brak_kolumny', not exists (select 1 from information_schema.columns
                                     where table_schema = 'public' and table_name = 'profiles' and column_name = 'public_ranking'),
    'ok_e_brak_truncate', not has_table_privilege('authenticated', 'public.profiles', 'TRUNCATE'),
    'ok_e_select_zostaje', has_table_privilege('authenticated', 'public.profiles', 'SELECT'),
    'ok_e_update_nick_zostaje', has_column_privilege('authenticated', 'public.profiles', 'nick', 'UPDATE'),
    'ok_e_bet_results_bez_execute', not has_function_privilege('authenticated', 'public.bet_results(text,uuid,uuid)', 'EXECUTE'));

  raise exception 'WYNIK_TESTU %', res;
end
$test$;
