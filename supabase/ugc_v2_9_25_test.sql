-- Typer49 – TEST migracji ugc_v2_9_25.sql (zasady grup, zgłoszenia). Jedna transakcja BEGIN … ROLLBACK – nic nie zostaje.
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe; potem ROLLBACK.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true.
-- Istniejące tabele: tylko INSERT fikcyjnych wierszy (auth.users → trigger zakłada profiles, groups, group_members),
-- bez DROP/TRUNCATE/DELETE/UPDATE. Jedyny UPDATE to accept_group_rules() na profilu fikcyjnego konta A.
begin;
-- v2.9.25 (15.12.2026): zasady grup i zgłoszenia treści (zasady Google Play o treściach użytkowników – UGC;
-- odpowiedzi prawne P20 wariant A i P21). Idempotentne – można uruchomić ponownie.
-- Test (cofany): supabase/ugc_v2_9_25_test.sql.
--  1. profiles.rules_accepted_at – data akceptacji „Zasad grup i pseudonimów”; ustawia ją tylko funkcja accept_group_rules().
--  2. reports – zgłoszenia pseudonimu albo nazwy grupy. Bez wolnego tekstu. Użytkownik może tylko DODAĆ zgłoszenie
--     (członek grupy, za siebie, nie na siebie); odczyt, zmiana i usuwanie tylko administrator (service_role / SQL Editor).
--     Zgłoszenia znikają razem z kontem zgłaszającego albo zgłoszonego i razem z grupą (ON DELETE CASCADE),
--     a najpóźniej 12 miesięcy od złożenia (pg_cron typer-reports-cleanup).
--  3. group_member_list(grupa) – lista członków grupy (do przycisku „Zgłoś pseudonim”); tylko dla członków.
--  4. reports_health() – liczba zgłoszeń „nowe” i data najstarszego, dla Strażnika (klucz publiczny, bez danych osobowych).

-- 1. data akceptacji zasad
alter table public.profiles add column if not exists rules_accepted_at timestamptz;
grant select (rules_accepted_at) on public.profiles to authenticated;

create or replace function public.accept_group_rules() returns timestamptz
language plpgsql security definer set search_path = '' as $$
declare t timestamptz;
begin
  if auth.uid() is null then raise exception 'Zaloguj się'; end if;
  update public.profiles set rules_accepted_at = coalesce(rules_accepted_at, now())
   where id = auth.uid() returning rules_accepted_at into t;
  return t;
end $$;
revoke all on function public.accept_group_rules() from public, anon;
grant execute on function public.accept_group_rules() to authenticated;

-- 2. zgłoszenia
create table if not exists public.reports (
  id             bigint generated always as identity primary key,
  created_at     timestamptz not null default now(),
  reporter_id    uuid not null default auth.uid() references auth.users (id) on delete cascade,
  group_id       uuid not null references public.groups (id) on delete cascade,
  target_user_id uuid references auth.users (id) on delete cascade,      -- null = zgłoszona nazwa grupy
  kind           text not null check (kind in ('nick', 'group_name')),
  status         text not null default 'nowe' check (status in ('nowe', 'rozpatrzone')),
  resolved_at    timestamptz,
  decision       text,                                                     -- wpisuje tylko administrator
  constraint reports_target_ok check ((kind = 'nick') = (target_user_id is not null)),
  constraint reports_once unique nulls not distinct (reporter_id, group_id, target_user_id, kind)
);
create index if not exists reports_reporter_idx on public.reports (reporter_id, created_at);
create index if not exists reports_target_idx   on public.reports (target_user_id);
create index if not exists reports_group_idx    on public.reports (group_id);
create index if not exists reports_status_idx   on public.reports (status, created_at);

alter table public.reports enable row level security;
revoke all on public.reports from public, anon, authenticated;
grant insert (group_id, target_user_id, kind) on public.reports to authenticated;

drop policy if exists "zgłoszenia: dodaje członek grupy" on public.reports;
create policy "zgłoszenia: dodaje członek grupy" on public.reports for insert to authenticated with check (
  reporter_id = (select auth.uid())
  and status = 'nowe' and resolved_at is null and decision is null
  and public.is_group_member(group_id)
  and (target_user_id is null or (
        target_user_id <> (select auth.uid())
        and exists (select 1 from public.group_members m where m.group_id = reports.group_id and m.user_id = reports.target_user_id))));

-- limit: 20 zgłoszeń na konto w ciągu doby
create or replace function public.reports_limit() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if (select count(*) from public.reports where reporter_id = new.reporter_id
       and created_at > now() - interval '24 hours') >= 20 then
    raise exception 'Za dużo zgłoszeń w ciągu doby. Spróbuj jutro.';
  end if;
  return new;
end $$;
revoke all on function public.reports_limit() from public, anon, authenticated;
drop trigger if exists reports_limit_trg on public.reports;
create trigger reports_limit_trg before insert on public.reports for each row execute function public.reports_limit();

-- 3. członkowie grupy (pseudonim jak w wynikach grupy)
create or replace function public.group_member_list(p_group uuid)
returns table (member_id uuid, nick text, is_me boolean)
language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_column
begin
  if auth.uid() is null then raise exception 'Zaloguj się'; end if;
  if not public.is_group_member(p_group) then raise exception 'Nie należysz do tej grupy'; end if;
  return query
  select m.user_id, coalesce(p.nick, 'Gracz ' || upper(left(m.user_id::text, 4))), m.user_id = auth.uid()
  from public.group_members m left join public.profiles p on p.id = m.user_id
  where m.group_id = p_group
  order by m.user_id = auth.uid() desc, lower(coalesce(p.nick, 'gracz ' || m.user_id::text));
end $$;
revoke all on function public.group_member_list(uuid) from public, anon;
grant execute on function public.group_member_list(uuid) to authenticated;

-- 4. Strażnik: tylko liczba i data, bez identyfikatorów
create or replace function public.reports_health()
returns table (new_count int, oldest_new timestamptz)
language sql stable security definer set search_path = '' as $$
  select count(*)::int, min(created_at) from public.reports where status = 'nowe';
$$;
revoke all on function public.reports_health() from public;
grant execute on function public.reports_health() to anon, authenticated;

-- 5. sprzątanie: zgłoszenia starsze niż 12 miesięcy (codziennie 03:37 UTC)
do $$ begin
  perform cron.unschedule(jobid) from cron.job where jobname = 'typer-reports-cleanup';
  perform cron.schedule('typer-reports-cleanup', '37 3 * * *',
    $c$delete from public.reports where created_at < now() - interval '12 months'$c$);
end $$;

do $test$
declare
  a uuid := gen_random_uuid();   -- właściciel grupy
  b uuid := gen_random_uuid();   -- członek
  c uuid := gen_random_uuid();   -- spoza grupy
  g uuid; g2 uuid; code text;
  n int; t timestamptz;
  res jsonb := '{}'::jsonb;
begin
  insert into auth.users (id, email, aud, role) values
    (a, 'test-ugc-a-' || a || '@example.invalid', 'authenticated', 'authenticated'),
    (b, 'test-ugc-b-' || b || '@example.invalid', 'authenticated', 'authenticated'),
    (c, 'test-ugc-c-' || c || '@example.invalid', 'authenticated', 'authenticated');
  insert into public.groups (name, owner_id) values ('Test UGC', a) returning id, invite_code into g, code;
  insert into public.group_members (group_id, user_id) values (g, a), (g, b);
  insert into public.groups (name, owner_id) values ('Test UGC 2', c) returning id into g2;
  insert into public.group_members (group_id, user_id) values (g2, c);

  -- ===== jako A (członek)
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  select rules_accepted_at into t from public.profiles where id = a;
  res := res || jsonb_build_object('ok_brak_akceptacji_na_start', t is null);
  t := public.accept_group_rules();
  res := res || jsonb_build_object('ok_akceptacja_zapisana', t is not null);
  res := res || jsonb_build_object('ok_akceptacja_nie_zmienia_daty', public.accept_group_rules() = t);
  select count(*) into n from public.group_member_list(g);
  res := res || jsonb_build_object('ok_lista_czlonkow', n = 2);
  select count(*) into n from public.group_member_list(g) where is_me and member_id = a;
  res := res || jsonb_build_object('ok_lista_ja', n = 1);
  begin perform * from public.group_member_list(g2); res := res || '{"ok_lista_obcej_grupy_odmowa": false}';
  exception when others then res := res || '{"ok_lista_obcej_grupy_odmowa": true}'; end;

  insert into public.reports (group_id, target_user_id, kind) values (g, b, 'nick');
  res := res || '{"ok_zgloszenie_pseudonimu": true}';
  insert into public.reports (group_id, target_user_id, kind) values (g, null, 'group_name');
  res := res || '{"ok_zgloszenie_nazwy_grupy": true}';
  begin insert into public.reports (group_id, target_user_id, kind) values (g, b, 'nick'); res := res || '{"ok_ponowne_odrzucone": false}';
  exception when unique_violation then res := res || '{"ok_ponowne_odrzucone": true}'; end;
  begin insert into public.reports (group_id, target_user_id, kind) values (g, null, 'group_name'); res := res || '{"ok_ponowne_nazwa_odrzucone": false}';
  exception when unique_violation then res := res || '{"ok_ponowne_nazwa_odrzucone": true}'; end;
  begin insert into public.reports (group_id, target_user_id, kind) values (g, a, 'nick'); res := res || '{"ok_nie_na_siebie": false}';
  exception when insufficient_privilege then res := res || '{"ok_nie_na_siebie": true}'; end;
  begin insert into public.reports (group_id, target_user_id, kind) values (g, c, 'nick'); res := res || '{"ok_cel_spoza_grupy_odrzucony": false}';
  exception when insufficient_privilege then res := res || '{"ok_cel_spoza_grupy_odrzucony": true}'; end;
  begin insert into public.reports (group_id, target_user_id, kind) values (g2, null, 'group_name'); res := res || '{"ok_obca_grupa_odrzucona": false}';
  exception when insufficient_privilege then res := res || '{"ok_obca_grupa_odrzucona": true}'; end;
  begin insert into public.reports (reporter_id, group_id, target_user_id, kind) values (b, g, null, 'group_name'); res := res || '{"ok_bez_podszywania": false}';
  exception when insufficient_privilege then res := res || '{"ok_bez_podszywania": true}'; end;
  begin insert into public.reports (group_id, target_user_id, kind, status) values (g, b, 'group_name', 'rozpatrzone'); res := res || '{"ok_bez_statusu": false}';
  exception when insufficient_privilege then res := res || '{"ok_bez_statusu": true}'; end;
  begin perform count(*) from public.reports; res := res || '{"ok_brak_odczytu": false}';
  exception when insufficient_privilege then res := res || '{"ok_brak_odczytu": true}'; end;
  execute 'reset role';

  -- ===== jako C (spoza grupy g)
  perform set_config('request.jwt.claims', json_build_object('sub', c, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin insert into public.reports (group_id, target_user_id, kind) values (g, b, 'nick'); res := res || '{"ok_nieczlonek_nie_zglosi": false}';
  exception when insufficient_privilege then res := res || '{"ok_nieczlonek_nie_zglosi": true}'; end;
  begin perform * from public.group_member_list(g); res := res || '{"ok_nieczlonek_bez_listy": false}';
  exception when others then res := res || '{"ok_nieczlonek_bez_listy": true}'; end;
  execute 'reset role';

  -- ===== anon: Strażnik widzi tylko liczbę i datę; nie doda zgłoszenia
  perform set_config('request.jwt.claims', json_build_object('role', 'anon')::text, true);
  execute 'set local role anon';
  select h.new_count into n from public.reports_health() h;
  res := res || jsonb_build_object('ok_straznik_liczba', n >= 2);
  begin insert into public.reports (group_id, target_user_id, kind) values (g, null, 'group_name'); res := res || '{"ok_anon_nie_zglosi": false}';
  exception when insufficient_privilege then res := res || '{"ok_anon_nie_zglosi": true}'; end;
  execute 'reset role';

  -- ===== limit 20 na dobę (2 + 18 zgłoszeń A w fikcyjnych grupach testu, 21. odrzucone)
  for i in 1..18 loop
    insert into public.groups (name, owner_id) values ('Test UGC L' || i, c) returning id into g2;
    insert into public.group_members (group_id, user_id) values (g2, c), (g2, a);
    insert into public.reports (reporter_id, group_id, kind) values (a, g2, 'group_name');
  end loop;
  select count(*) into n from public.reports where reporter_id = a;   -- 2 + 18 = 20
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin insert into public.reports (group_id, target_user_id, kind) values (g2, c, 'nick'); res := res || jsonb_build_object('ok_limit_doby', false, 'n', n);
  exception when raise_exception then res := res || jsonb_build_object('ok_limit_doby', n = 20); end;
  execute 'reset role';

  -- ===== cron i kaskady
  res := res || jsonb_build_object('ok_cron', exists (select 1 from cron.job where jobname = 'typer-reports-cleanup' and schedule = '37 3 * * *'));
  -- kaskady sprawdzane w katalogu (bez usuwania kont): FK do auth.users i groups = ON DELETE CASCADE
  res := res || jsonb_build_object('ok_kaskady', (select count(*) from pg_constraint where conrelid = 'public.reports'::regclass
                                    and contype = 'f' and confdeltype = 'c') = 3);
  res := res || jsonb_build_object('ok_brak_update_delete_dla_uzytkownikow',
       not has_table_privilege('authenticated', 'public.reports', 'UPDATE') and not has_table_privilege('authenticated', 'public.reports', 'DELETE')
       and not has_table_privilege('authenticated', 'public.reports', 'SELECT') and not has_table_privilege('anon', 'public.reports', 'INSERT'));
  res := res || jsonb_build_object('ok_kolumna_select', has_column_privilege('authenticated', 'public.profiles', 'rules_accepted_at', 'SELECT')
                                    and not has_column_privilege('authenticated', 'public.profiles', 'rules_accepted_at', 'UPDATE'));
  raise exception 'WYNIK_TESTU %', res;
end $test$;
rollback;
