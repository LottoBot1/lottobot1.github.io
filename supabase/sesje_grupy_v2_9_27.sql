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
