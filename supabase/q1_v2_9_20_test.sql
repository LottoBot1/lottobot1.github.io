-- Typer49 – TEST migracji q1_v2_9_20.sql (Q1-01, Q1-08, B1). Nic nie zostawia – wszystko jest cofane.
-- Uruchom PRZED q1_v2_9_20.sql. Środek pliku to kopia zmian z q1_v2_9_20.sql (bez begin/commit).
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe: błąd cofa wszystkie zmiany testu.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true; md5_przed = md5_po (wyniki istniejących zakładów bez zmian).
begin;

-- odcisk wyników PRZED zmianą: bet_results (bez grupy i każda grupa, 3 okresy) + my_stats każdej osoby
create temp table t49_md5 (k text primary key, v text) on commit drop;
create or replace function pg_temp.t49_odcisk() returns text language plpgsql as $f$
declare u uuid; s text := ''; per text; g uuid;
begin
  foreach per in array array['week', 'month', 'all'] loop
    s := s || per || ':' || coalesce((select string_agg(r.user_id || '=' || r.best, ',' order by r.user_id, r.best)
                                      from public.bet_results(per, null, null) r), '') || ';';
    for g in select id from public.groups order by id loop
      s := s || per || '/' || g || ':' || coalesce((select string_agg(r.user_id || '=' || r.best, ',' order by r.user_id, r.best)
                                                    from public.bet_results(per, g, null) r), '') || ';';
    end loop;
  end loop;
  for u in select distinct user_id from public.bets order by 1 loop
    perform set_config('request.jwt.claims', json_build_object('sub', u, 'role', 'authenticated')::text, true);
    execute 'set local role authenticated';
    foreach per in array array['week', 'month', 'all'] loop
      s := s || 'my/' || u || '/' || per || ':' || coalesce((select string_agg(m::text, ',') from public.my_stats(per) m), '') || ';';
    end loop;
    execute 'reset role';
  end loop;
  return md5(s) || ' (' || (select count(*) from public.bet_results('all', null, null)) || ' wyników)';
end $f$;
insert into t49_md5 values ('przed', pg_temp.t49_odcisk());

-- ================= kopia q1_v2_9_20.sql =================
create or replace function public.bet_nums_ok(n smallint[]) returns boolean
language sql immutable parallel safe set search_path = '' as $$
  select n is not null
     and array_ndims(n) = 1
     and array_lower(n, 1) = 1
     and array_length(n, 1) = 6
     and (select count(*) filter (where x between 1 and 49) = 6 and count(distinct x) = 6
            from unnest(n) x)
$$;
grant execute on function public.bet_nums_ok(smallint[]) to authenticated, service_role;

alter table public.bets drop constraint if exists bets_nums_valid;
alter table public.bets add constraint bets_nums_valid check (public.bet_nums_ok(nums));

revoke truncate, references, trigger on public.bets from authenticated;

drop function if exists public.push_health();
create function public.push_health()
returns table (draw_no int, draw_date date, draw_time timestamptz,
               started_at timestamptz, finished_at timestamptz, attempts int,
               failed int, has_error boolean)
language sql stable security definer set search_path = '' as $$
  select d.no, d.draw_date, d.draw_time, r.started_at, r.finished_at, r.attempts,
         r.failed, r.error is not null
  from (select dr.no, dr.draw_date, dr.draw_time from public.draws dr
         where dr.game = 'lotto' order by dr.draw_time desc limit 1) d
  left join public.push_runs r on r.ref = 'lotto:' || d.no;
$$;
revoke all on function public.push_health() from public;
grant execute on function public.push_health() to anon, authenticated;
-- ========================================================

do $test$
declare
  a   uuid := gen_random_uuid();
  res jsonb := '{}'::jsonb;
  ok  boolean;
  msg text;
  bad text[] := array['{7,7,7,7,7,7}',
                      '{{7,11,19,23,31,45},{7,11,19,23,31,45},{7,11,19,23,31,45},{7,11,19,23,31,45},{7,11,19,23,31,45},{7,11,19,23,31,45}}',
                      '{{7},{11},{19},{23},{31},{45}}',
                      '{1,2,NULL,4,5,6}',
                      '{1,2,3,4,5,6,7}',
                      '{0,2,3,4,5,6}',
                      '{1,2,3,4,5,50}',
                      '[0:5]={1,2,3,4,5,6}'];
  nazwy text[] := array['7x6', 'tablica_6x6', 'tablica_6x1', 'null_w_srodku', '7_liczb', 'zero', '50', 'zly_indeks'];
  i int;
  cols text;
begin
  insert into auth.users (id, email, aud, role) values
    (a, 'test-v2920-' || a || '@example.invalid', 'authenticated', 'authenticated');
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';

  for i in 1 .. array_length(bad, 1) loop
    begin
      insert into public.bets (user_id, id, created_at, nums) values (a, 'test-v2920-' || i, now(), bad[i]::smallint[]);
      ok := false;
    exception when others then ok := true; msg := sqlerrm;
    end;
    res := res || jsonb_build_object('ok_odrzucone_' || nazwy[i], ok);
  end loop;
  res := res || jsonb_build_object('komunikat_przyklad', msg);

  begin
    insert into public.bets (user_id, id, created_at, nums) values (a, 'test-v2920-ok', now(), '{3,14,15,22,41,49}');
    ok := true;
  exception when others then ok := false; msg := sqlerrm;
  end;
  res := res || jsonb_build_object('ok_poprawny_przyjety', ok);
  -- zmiana na złe liczby też odrzucona
  begin
    update public.bets set nums = '{3,3,15,22,41,49}' where user_id = a and id = 'test-v2920-ok';
    ok := false;
  exception when others then ok := true;
  end;
  res := res || jsonb_build_object('ok_update_na_zle_odrzucony', ok);
  execute 'reset role';

  -- B1
  res := res || jsonb_build_object('ok_b1_bez_truncate_references_trigger',
    not has_table_privilege('authenticated', 'public.bets', 'TRUNCATE')
    and not has_table_privilege('authenticated', 'public.bets', 'REFERENCES')
    and not has_table_privilege('authenticated', 'public.bets', 'TRIGGER'),
    'ok_b1_select_insert_update_delete',
    has_table_privilege('authenticated', 'public.bets', 'SELECT')
    and has_table_privilege('authenticated', 'public.bets', 'INSERT')
    and has_table_privilege('authenticated', 'public.bets', 'UPDATE')
    and has_table_privilege('authenticated', 'public.bets', 'DELETE'));

  -- Q1-08: anon widzi push_health bez liczby osób i wysłanych
  select string_agg(attname, ',' order by attnum) into cols
    from pg_attribute where attrelid = (select typrelid from pg_type where oid =
      (select prorettype from pg_proc where proname = 'push_health' and pronamespace = 'public'::regnamespace));
  cols := coalesce(cols, (select array_to_string(proargnames, ',') from pg_proc where proname = 'push_health' and pronamespace = 'public'::regnamespace));
  res := res || jsonb_build_object('push_health_kolumny', cols,
                                   'ok_push_health_bez_users_sent', cols not like '%users%' and cols not like '%sent%');
  execute 'set local role anon';
  begin
    perform * from public.push_health();
    ok := true;
  exception when others then ok := false; msg := sqlerrm;
  end;
  execute 'reset role';
  res := res || jsonb_build_object('ok_push_health_anon_dziala', ok);

  -- wyniki istniejących zakładów bez zmian
  delete from public.bets where user_id = a;
  insert into t49_md5 values ('po', pg_temp.t49_odcisk());
  res := res || jsonb_build_object('md5_przed', (select v from t49_md5 where k = 'przed'),
                                   'md5_po', (select v from t49_md5 where k = 'po'),
                                   'ok_wyniki_bez_zmian', (select count(distinct v) = 1 from t49_md5));
  raise exception 'WYNIK_TESTU %', res;
end $test$;
