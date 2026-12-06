-- v2.9.17 (6.12.2026): R3 + G1. Idempotentne – można uruchomić ponownie.
-- Test przed uruchomieniem: r3_g1_grupy_test.sql (wszystko cofa). Cofnięcie: kopia lokalna poza repo
-- (C:\Claude Ai\typer49-kopie\2026-12-06\cofniecie.sql).
--
-- R3: usunięcie kolumny profiles.public_ranking (klient nie czyta jej od v2.9.16, ranking ogólny wyłączony – R1/R2)
--     oraz odebranie authenticated INSERT/DELETE/TRUNCATE na profiles. Profil zakłada tylko handle_new_user(),
--     a usuwa kaskada z delete_my_account() – obie SECURITY DEFINER. Zostaje SELECT i UPDATE(nick).
-- G1: bet_results przy p_group liczy tylko zakłady rozliczone w losowaniach PO dołączeniu członka do grupy
--     (draw_time > group_members.joined_at). Wyjście i ponowne dołączenie = nowy joined_at = liczenie od nowa.
--     Bez grupy (my_stats, p_group = null) – bez zmian.

begin;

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

commit;
