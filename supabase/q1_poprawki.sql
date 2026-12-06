-- v2.9.19 (6.12.2026): poprawki z przeglądu Q1 (Q1-01, Q1-03). Idempotentne – można uruchomić ponownie.
-- Test przed uruchomieniem: q1_poprawki_test.sql (wszystko cofa). Cofnięcie: kopia lokalna poza repo
-- (C:\Claude Ai\typer49-kopie\2026-12-06-v2.9.19\cofniecie.sql).
--
-- Q1-01: zmiana „z Plusem” (plus) albo gry (base) w zakładzie PO losowaniu, do którego należy, zdejmuje zakład
--        z wyników grup (ranked = false) – tak jak dotąd zmiana liczb albo godziny. Przed losowaniem nic się nie zmienia.
--        Aplikacja nie zmienia plus/base w zapisanym zakładzie; ograniczenie UPDATE do kolumn NIE jest możliwe,
--        bo synchronizacja (upsert) wysyła wszystkie kolumny zakładu.
-- Q1-03: push_subscribe przyjmuje tylko adresy https usług powiadomień przeglądarek (Google FCM, Mozilla, Apple,
--        Microsoft WNS) i nie przepisuje adresu zapisanego na innym koncie (błąd zamiast przejęcia).
--        Funkcja Supabase „powiadomienia” bez zmian.

begin;

create or replace function public.bets_ranked() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    new.ranked := new.id not like 'dev-%'
                  and new.created_at between now() - interval '15 minutes' and now() + interval '15 minutes'
                  and not public.draw_passed(new.created_at, now());
  elsif new.nums is distinct from old.nums or new.created_at is distinct from old.created_at then
    new.ranked := false;
  elsif new.plus is distinct from old.plus or new.base is distinct from old.base then
    -- Q1-01: zmiana Plusa/gry liczy się tylko, jeśli losowanie zakładu jeszcze się nie odbyło
    new.ranked := old.ranked and not public.draw_passed(old.created_at, now());
  else
    new.ranked := old.ranked;
  end if;
  return new;
end $$;

create or replace function public.push_subscribe(p_endpoint text, p_p256dh text, p_auth text, p_hide boolean default false)
returns void
language plpgsql security definer set search_path = '' as $$
declare owner uuid;
begin
  if auth.uid() is null then raise exception 'Brak zalogowanego użytkownika'; end if;
  -- Q1-03: tylko usługi powiadomień przeglądarek (Chrome/Edge na Androidzie/Opera/Samsung – FCM, Firefox – Mozilla,
  -- Safari – Apple, Edge na Windows – WNS)
  if p_endpoint is null or p_endpoint !~* ('^https://(fcm\.googleapis\.com'
       || '|([a-z0-9-]+\.)*push\.services\.mozilla\.com'
       || '|([a-z0-9-]+\.)*push\.apple\.com'
       || '|([a-z0-9-]+\.)*notify\.windows\.com)/') then
    raise exception 'Nieobsługiwany adres powiadomień tej przeglądarki';
  end if;
  select s.user_id into owner from public.push_subscriptions s where s.endpoint = p_endpoint;
  if owner is not null and owner <> auth.uid() then
    raise exception 'Na tym urządzeniu powiadomienia są włączone dla innego konta. Wyłącz je tam i spróbuj ponownie.';
  end if;
  if (select count(*) from public.push_subscriptions where user_id = auth.uid() and endpoint <> p_endpoint) >= 20 then
    raise exception 'Limit 20 urządzeń z powiadomieniami';
  end if;
  insert into public.push_subscriptions (endpoint, user_id, p256dh, auth, hide_details)
  values (p_endpoint, auth.uid(), p_p256dh, p_auth, coalesce(p_hide, false))
  on conflict (endpoint) do update
    set p256dh = excluded.p256dh, auth = excluded.auth,
        hide_details = excluded.hide_details, updated_at = now()
    where public.push_subscriptions.user_id = excluded.user_id;
end $$;
revoke all on function public.push_subscribe(text, text, text, boolean) from public, anon;
grant execute on function public.push_subscribe(text, text, text, boolean) to authenticated;

commit;
