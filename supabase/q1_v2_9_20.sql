-- v2.9.20 (9.12.2026): poprawki z pełnego przeglądu Q1 (Q1-01, Q1-08, B1). Idempotentne – można uruchomić ponownie.
-- Test przed uruchomieniem: q1_v2_9_20_test.sql (wszystko cofa). Cofnięcie: kopia lokalna poza repo
-- (C:\Claude Ai\typer49-kopie\2026-12-09-v2.9.20\cofniecie.sql).
--
-- Q1-01: liczby zakładu (bets.nums) muszą być JEDNOWYMIAROWĄ tablicą 6 RÓŻNYCH liczb 1–49 bez NULL.
--        Dotąd baza przyjmowała np. {7,7,7,7,7,7}, tablicę 6×6 albo NULL w środku i liczyła z nich
--        fałszywe trafienia (wyniki grup, Moje statystyki, treść powiadomienia). Przed zmianą: 0 złych wierszy.
-- Q1-08: push_health() (klucz publiczny, Strażnik) nie zwraca już liczby osób ani wysłanych powiadomień –
--        tylko czas, liczbę prób, liczbę nieudanych i „był błąd: tak/nie”.
-- B1:    authenticated bez TRUNCATE/REFERENCES/TRIGGER na public.bets (zostaje SELECT/INSERT/UPDATE/DELETE + RLS).
begin;

-- ---------------------------------------------------------------- Q1-01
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

-- ---------------------------------------------------------------- B1
revoke truncate, references, trigger on public.bets from authenticated;

-- ---------------------------------------------------------------- Q1-08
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

commit;
