-- Typer49 – TEST migracji a1_r1_ranking.sql (A1, R1, uprawnienia profilu). Nic nie zostawia – wszystko jest cofane.
-- Uruchom PRZED a1_r1_ranking.sql. Środek pliku to dokładna kopia a1_r1_ranking.sql.
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe: błąd cofa wszystkie zmiany testu.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true.
do $test$
declare
  a   uuid := gen_random_uuid();
  b   uuid := gen_random_uuid();
  c   uuid := gen_random_uuid();
  g   uuid;
  old_rk jsonb;
  new_rk jsonb;
  n   int;
  res jsonb := '{}'::jsonb;
begin
  -- dane przed migracją (jako postgres): 3 fikcyjne konta, grupa A+B, zakłady rankingowe na losowanie 03.12.2026
  insert into auth.users (id, email, aud, role) values
    (a, 'test-a1-a-' || a || '@example.invalid', 'authenticated', 'authenticated'),
    (b, 'test-a1-b-' || b || '@example.invalid', 'authenticated', 'authenticated'),
    (c, 'test-a1-c-' || c || '@example.invalid', 'authenticated', 'authenticated');
  update public.profiles set nick = 'tA1_' || left(replace(id::text, '-', ''), 8) where id in (a, b, c);
  insert into public.groups (id, name, owner_id) values (gen_random_uuid(), 'Test A1', a) returning id into g;
  insert into public.group_members (group_id, user_id) values (g, a), (g, b);
  alter table public.bets disable trigger bets_ranked_trg;
  insert into public.bets (user_id, id, created_at, nums, method, plus, played, ranked) values
    (a, 'test-a1-r1', '2026-12-03 20:00+01', '{10,28,30,1,2,3}',    'manual', false, true, true),
    (a, 'test-a1-r2', '2026-12-02 12:00+01', '{10,28,30,33,2,3}',   'manual', false, true, true),
    (b, 'test-a1-r3', '2026-12-03 20:00+01', '{1,3,14,15,22,7}',    'manual', true,  true, true),
    (c, 'test-a1-r4', '2026-12-03 20:00+01', '{10,28,30,33,36,7}',  'manual', false, true, true);
  alter table public.bets enable trigger bets_ranked_trg;

  -- ranking grupy PRZED migracją (jako A)
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  select coalesce(jsonb_agg(to_jsonb(r) order by r.pos), '[]') into old_rk from public.ranking('all', g) r;
  execute 'reset role';

  execute $ddl$
-- Typer49 – A1 + R1 (+ uprawnienia profilu), 04.12.2026.
-- Uruchom w Supabase: SQL Editor → New query → wklej całość → Run. Skrypt jest idempotentny.
-- Kolejność: najpierw a1_r1_ranking_test.sql (test, nic nie zostawia), potem ten plik.
-- Uruchamiaj PO stage2.sql i etap4_logowanie.sql (nadpisuje ich wersje bets_ranked() i ranking()).
-- Cofnięcie: kopia definicji i cofniecie.sql w C:\Claude Ai\typer49-kopie\2026-12-04\ (lokalnie, poza repo).

-- A1. Zakład, który dotarł do bazy już po godzinie losowania (wt/czw/sob 22:00 czasu polskiego),
--     choć zapisano go przed nią, nie liczy się do rankingu grup (ranked = false).
--     Dotąd wystarczało ±15 min między created_at a chwilą zapisu w bazie – zakład zapisany o 21:58 offline
--     i wysłany o 22:10 (po losowaniu) mógł liczyć się do rankingu. Odchylenie created_at w przyszłość: bez zmian.
--     draw_passed(od, do) = czy między „od” (wyłącznie) a „do” (włącznie) wypada godzina losowania z terminarza.
create or replace function public.draw_passed(p_from timestamptz, p_to timestamptz) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1
    from generate_series((p_from at time zone 'Europe/Warsaw')::date,
                         (p_to   at time zone 'Europe/Warsaw')::date,
                         interval '1 day') g(d)
    where extract(isodow from g.d) in (2, 4, 6)
      and public.draw_time_pl(g.d::date) > p_from
      and public.draw_time_pl(g.d::date) <= p_to
  );
$$;
revoke all on function public.draw_passed(timestamptz, timestamptz) from public, anon;
grant execute on function public.draw_passed(timestamptz, timestamptz) to authenticated, service_role;

create or replace function public.bets_ranked() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    new.ranked := new.id not like 'dev-%'
                  and new.created_at between now() - interval '15 minutes' and now() + interval '15 minutes'
                  and not public.draw_passed(new.created_at, now());
  elsif new.nums is distinct from old.nums or new.created_at is distinct from old.created_at then
    new.ranked := false;
  else
    new.ranked := old.ranked;
  end if;
  return new;
end $$;
drop trigger if exists bets_ranked_trg on public.bets;
create trigger bets_ranked_trg before insert or update on public.bets
  for each row execute function public.bets_ranked();

-- R1. Ranking ogólny wyłączony także w bazie (w aplikacji od v2.9.15): ranking(okres, null) zwraca odmowę.
--     Z id grupy – jak dotąd, tylko dla członków grupy. Funkcja nie czyta już profiles.public_ranking.
create or replace function public.ranking(p_period text default 'month', p_group uuid default null)
returns table(pos integer, nick text, is_me boolean, bets integer, avg_hits numeric, best integer, hits3 integer)
language plpgsql stable security definer set search_path = '' as $$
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
         coalesce(p.nick, 'Gracz ' || upper(left(p.id::text, 4))),
         a.user_id = auth.uid(), a.n, a.av, a.mx, a.h3
  from agg a join public.profiles p on p.id = a.user_id
  order by 1
  limit 100;
end $$;
revoke all on function public.ranking(text, uuid) from public, anon;
grant execute on function public.ranking(text, uuid) to authenticated, service_role;

-- R2 (część bazy, krok 1 z 2): użytkownik może zmieniać w profilu tylko pseudonim.
--     Kolumna public_ranking zostaje na razie w tabeli – aplikacja do v2.9.15 jeszcze ją odczytuje.
--     Usunięcie kolumny: osobna migracja, gdy stare wersje aplikacji wygasną (decyzja właściciela 04.12.2026).
--     Ustawienie „pokazuj mnie w rankingu publicznym” jest kasowane (wszystkim false = wartość domyślna),
--     żeby baza nie przechowywała już tego wyboru (privacy.html od 4.12.2026 go nie wymienia).
revoke update on public.profiles from authenticated;
grant update (nick) on public.profiles to authenticated;
update public.profiles set public_ranking = false where public_ranking;
  $ddl$;

  -- czyste testy funkcji draw_passed (czas polski)
  res := res || jsonb_build_object(
    'ok_dp_czw_2155_2205', public.draw_passed('2026-12-03 21:55+01', '2026-12-03 22:05+01') = true,
    'ok_dp_czw_2140_2155', public.draw_passed('2026-12-03 21:40+01', '2026-12-03 21:55+01') = false,
    'ok_dp_pt_2155_2205',  public.draw_passed('2026-12-04 21:55+01', '2026-12-04 22:05+01') = false,
    'ok_dp_dokladnie_2200', public.draw_passed('2026-12-05 21:59+01', '2026-12-05 22:00+01') = true,
    'ok_dp_od_2200',       public.draw_passed('2026-12-05 22:00+01', '2026-12-05 22:10+01') = false,
    'ok_dp_lato_sob',      public.draw_passed('2026-10-24 21:55+02', '2026-10-24 22:05+02') = true,
    'ok_dp_lato_utc_2155', public.draw_passed('2026-10-24 19:55+00', '2026-10-24 20:05+00') = true,
    'ok_dp_przez_noc',     public.draw_passed('2026-12-05 21:50+01', '2026-12-06 00:10+01') = true,
    'ok_dp_przyszlosc',    public.draw_passed(now() + interval '10 minutes', now()) = false);

  -- jako zalogowany A
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';

  -- (a) zakład z created_at sprzed ostatniego losowania → ranked = false
  insert into public.bets (id, created_at, nums) values ('test-a1-a', '2026-12-03 21:55+01', '{1,2,3,4,5,6}');
  res := res || jsonb_build_object('ok_a_sprzed_losowania_false',
    (select not ranked from public.bets where user_id = a and id = 'test-a1-a'));

  -- (b) zwykłe zakłady → jak dotąd
  insert into public.bets (id, created_at, nums) values
    ('test-a1-b-teraz',  now(),                        '{1,2,3,4,5,7}'),
    ('test-a1-b-przysz', now() + interval '10 minutes', '{1,2,3,4,5,8}'),
    ('test-a1-b-5min',   now() - interval '5 minutes',  '{1,2,3,4,5,9}'),
    ('test-a1-b-20min',  now() - interval '20 minutes', '{1,2,3,4,5,10}'),
    ('dev-test-a1',      now(),                        '{1,2,3,4,5,11}');
  res := res || jsonb_build_object(
    'ok_b_teraz_true',     (select ranked from public.bets where user_id = a and id = 'test-a1-b-teraz'),
    'ok_b_przyszlosc_true',(select ranked from public.bets where user_id = a and id = 'test-a1-b-przysz'),
    'ok_b_5min_true',      (select ranked = not public.draw_passed(now() - interval '5 minutes', now()) from public.bets where user_id = a and id = 'test-a1-b-5min'),
    'ok_b_20min_false',    (select not ranked from public.bets where user_id = a and id = 'test-a1-b-20min'),
    'ok_b_dev_false',      (select not ranked from public.bets where user_id = a and id = 'dev-test-a1'));
  update public.bets set played = false where user_id = a and id = 'test-a1-b-teraz';
  res := res || jsonb_build_object('ok_b_zmiana_played_zostaje',
    (select ranked from public.bets where user_id = a and id = 'test-a1-b-teraz'));
  update public.bets set nums = '{1,2,3,4,5,12}' where user_id = a and id = 'test-a1-b-teraz';
  res := res || jsonb_build_object('ok_b_zmiana_liczb_false',
    (select not ranked from public.bets where user_id = a and id = 'test-a1-b-teraz'));

  -- (c) ranking(…, null) → odmowa
  begin
    perform * from public.ranking('all', null);
    res := res || jsonb_build_object('ok_c_null_odmowa', false);
  exception when others then
    res := res || jsonb_build_object('ok_c_null_odmowa', sqlerrm like 'Ranking ogólny jest wyłączony%', 'c_komunikat', sqlerrm);
  end;

  -- (d) ranking(…, grupa) → działa jak przed migracją (A i B, bez C spoza grupy)
  select coalesce(jsonb_agg(to_jsonb(r) order by r.pos), '[]') into new_rk from public.ranking('all', g) r;
  res := res || jsonb_build_object(
    'ok_d_grupa_jak_przed', new_rk = old_rk,
    'ok_d_grupa_2_osoby', jsonb_array_length(new_rk) = 2,
    'd_ranking', new_rk);
  execute 'reset role';
  perform set_config('request.jwt.claims', json_build_object('sub', c, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin
    perform * from public.ranking('all', g);
    res := res || jsonb_build_object('ok_d_obcy_odmowa', false);
  exception when others then
    res := res || jsonb_build_object('ok_d_obcy_odmowa', sqlerrm = 'Nie należysz do tej grupy');
  end;
  execute 'reset role';

  -- (e) profil: zmiana nicku działa; public_ranking i plan nie do zmiany; stary odczyt profilu (v2.9.15) działa
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  update public.profiles set nick = 'tA1_nowy' where id = a;
  get diagnostics n = row_count;
  res := res || jsonb_build_object('ok_e_nick_zmieniony', n = 1 and (select nick from public.profiles where id = a) = 'tA1_nowy');
  begin
    update public.profiles set public_ranking = true where id = a;
    res := res || jsonb_build_object('ok_e_public_ranking_zablokowane', false);
  exception when insufficient_privilege then
    res := res || jsonb_build_object('ok_e_public_ranking_zablokowane', true);
  end;
  begin
    update public.profiles set plan = 'premium' where id = a;
    res := res || jsonb_build_object('ok_e_plan_zablokowany', false);
  exception when insufficient_privilege then
    res := res || jsonb_build_object('ok_e_plan_zablokowany', true);
  end;
  res := res || jsonb_build_object('ok_e_stary_odczyt_profilu',
    (select count(*) = 1 from (select nick, created_at, public_ranking, plan, premium_until from public.profiles where id = a) x));
  execute 'reset role';

  raise exception 'WYNIK_TESTU %', res;
end
$test$;
