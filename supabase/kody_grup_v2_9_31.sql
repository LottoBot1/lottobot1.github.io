-- v2.9.31 (30.12.2026): dłuższe kody grup i limit nieudanych prób dołączenia. Idempotentne – można uruchomić ponownie.
-- Audyt 2026-12-16 (ŚREDNIE 6), odpowiedź prawna P27 pkt 4. Test (cofany): supabase/kody_grup_v2_9_31_test.sql.
--  1. new_invite_code(): 12 znaków z 32-znakowego alfabetu bez 0, 1, I, O (60 bitów, generator kryptograficzny
--     pgcrypto) – domyślna wartość groups.invite_code. Istniejące kody zostają bez zmian i działają dalej.
--  2. profiles.join_fails i join_fails_until: licznik nieudanych prób przy koncie. Bez adresu IP, bez wpisanych kodów
--     i bez osobnej tabeli. Licznik wygasa godzinę po pierwszej nieudanej próbie, a po 10. próbie – godzinę po niej.
--     Wygasły licznik zeruje cron „typer-join-fails-cleanup” (co godzinę, minuta 23), więc wartości zostają w bazie
--     najwyżej ok. 2 godziny od ostatniej nieudanej próby (ok. 3 od pierwszej). Usunięcie konta usuwa je razem z profilem.
--  3. join_group(): zły kod i blokada NIE rzucają wyjątku – wyjątek cofnąłby też zapis licznika. Funkcja zwraca
--     {"code":"P0001","message":…} i ustawia status 400 (PostgREST: response.status), czyli dokładnie taką odpowiedź,
--     jaką aplikacja dostawała dotąd przy „raise exception” – v2.9.30 i starsze pokazują komunikat bez zmian.
--     Sukces: id grupy (tekst JSON), jak dotąd. „for update” na wierszu profilu ustawia próby równoległe jednego konta
--     w kolejkę. Poprawny kod ani link do własnej grupy nie zwiększają licznika; poprawny kod też go nie zeruje
--     (inaczej kod własnej grupy pozwalałby zgadywać bez końca).
--  4. profiles: SELECT dla authenticated tylko na kolumnach, których używa aplikacja (dotąd na całej tabeli) – licznika
--     nie widać przez API. UPDATE bez zmian: tylko nick. Nowa kolumna widoczna dla aplikacji = nowy GRANT SELECT.

-- 1. kody
create or replace function public.new_invite_code() returns text
language sql volatile set search_path = '' as $$
  with r as materialized (select extensions.gen_random_bytes(12) as b)
  select string_agg(substr('23456789ABCDEFGHJKLMNPQRSTUVWXYZ', (get_byte(r.b, i) & 31) + 1, 1), '' order by i)
  from r, generate_series(0, 11) as i;
$$;
revoke all on function public.new_invite_code() from public, anon, authenticated;
alter table public.groups alter column invite_code set default public.new_invite_code();

-- 2. licznik przy koncie
alter table public.profiles add column if not exists join_fails smallint not null default 0;
alter table public.profiles add column if not exists join_fails_until timestamptz;

do $$ begin
  perform cron.unschedule(jobid) from cron.job where jobname = 'typer-join-fails-cleanup';
  perform cron.schedule('typer-join-fails-cleanup', '23 * * * *',
    $c$update public.profiles set join_fails = 0, join_fails_until = null where join_fails_until <= now()$c$);
end $$;

-- 3. dołączanie (zmiana typu wyniku uuid → jsonb wymaga drop + create)
drop function if exists public.join_group(text);
create function public.join_group(p_code text) returns jsonb
language plpgsql volatile security definer set search_path = '' as $$
declare
  c_limit constant int      := 10;        -- nieudanych prób na konto…
  c_time  constant interval := '1 hour';  -- …w tym czasie; tyle samo trwa blokada
  me    uuid := auth.uid();
  gid   uuid;
  fails int;
  until timestamptz;
  msg   text;
begin
  if me is null then raise exception 'Zaloguj się'; end if;

  -- blokada wiersza: równoległe próby tego samego konta czekają na siebie i widzą aktualny licznik
  select p.join_fails, p.join_fails_until into fails, until from public.profiles p where p.id = me for update;
  if not found then raise exception 'Brak profilu – zaloguj się ponownie'; end if;
  if until is null or until <= now() then fails := 0; until := null; end if;   -- licznik wygasł

  select g.id into gid from public.groups g where g.invite_code = upper(btrim(p_code));

  -- link do grupy, w której już jestem: zawsze działa i niczego nie liczy
  if gid is not null and exists (select 1 from public.group_members m where m.group_id = gid and m.user_id = me) then
    return to_jsonb(gid);
  end if;

  if fails >= c_limit then
    msg := 'Za dużo nieudanych prób dołączenia do grupy.';          -- także przy poprawnym kodzie (nie zdradzamy, że istnieje)
  elsif gid is null then
    fails := fails + 1;
    if fails = 1 or fails >= c_limit then until := now() + c_time; end if;
    update public.profiles set join_fails = fails, join_fails_until = until where id = me;
    msg := 'Nie ma grupy o takim kodzie.';
    if fails >= c_limit then msg := msg || ' Za dużo nieudanych prób.'; end if;
  end if;
  if msg is not null then
    if fails >= c_limit then
      msg := msg || ' Spróbuj ponownie za ' || greatest(1, ceil(extract(epoch from until - now()) / 60))::int || ' min.';
    end if;
    perform set_config('response.status', '400', true);
    return jsonb_build_object('code', 'P0001', 'message', msg, 'details', null, 'hint', null);
  end if;

  if (select count(*) from public.group_members where group_id = gid) >= 50 then
    raise exception 'Grupa jest pełna (max 50 osób)';
  end if;
  if (select count(*) from public.group_members where user_id = me) >= 20 then
    raise exception 'Możesz należeć do maksymalnie 20 grup';
  end if;
  insert into public.group_members (group_id, user_id) values (gid, me) on conflict do nothing;
  return to_jsonb(gid);
end $$;
revoke all on function public.join_group(text) from public, anon;
grant execute on function public.join_group(text) to authenticated;

-- 4. licznika nie widać przez API
revoke select on public.profiles from authenticated;
grant select (id, nick, created_at, plan, premium_until, rules_accepted_at) on public.profiles to authenticated;

notify pgrst, 'reload schema';
select 'OK: v2.9.31 kody grup 12 znaków, limit prób dołączenia' as wynik;
