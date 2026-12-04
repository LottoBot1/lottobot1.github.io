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
