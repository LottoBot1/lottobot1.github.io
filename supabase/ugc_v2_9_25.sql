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

select 'OK: v2.9.25 zasady grup i zgłoszenia' as wynik;
