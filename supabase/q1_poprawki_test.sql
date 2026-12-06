-- Typer49 – TEST migracji q1_poprawki.sql (Q1-01, Q1-03). Nic nie zostawia – wszystko jest cofane.
-- Uruchom PRZED q1_poprawki.sql. Środek pliku to kopia funkcji z q1_poprawki.sql (bez begin/commit).
-- Na końcu ZAWSZE pojawi się czerwony komunikat „WYNIK_TESTU {...}” – to celowe: błąd cofa wszystkie zmiany testu.
-- Oczekiwany wynik: wszystkie pola "ok_..." = true. Losowanie Lotto 05.12.2026 22:00 (czas polski) jest w bazie.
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

do $test$
declare
  a   uuid := gen_random_uuid();
  b   uuid := gen_random_uuid();
  ep  text;
  k1  text := repeat('k', 30);
  k2  text := repeat('a', 12);
  r   boolean;
  res jsonb := '{}'::jsonb;
  ok  boolean;
  msg text;
  u   text;
begin
  ep := 'https://fcm.googleapis.com/fcm/send/test-q1-' || a;
  insert into auth.users (id, email, aud, role) values
    (a, 'test-q1-a-' || a || '@example.invalid', 'authenticated', 'authenticated'),
    (b, 'test-q1-b-' || b || '@example.invalid', 'authenticated', 'authenticated');
  -- zakłady „po losowaniu” (losowanie 05.12 już było) – wstawione jako rankingowe z pominięciem wyzwalacza
  alter table public.bets disable trigger bets_ranked_trg;
  insert into public.bets (user_id, id, created_at, nums, method, base, plus, played, ranked) values
    (a, 'test-q1-old1', '2026-12-04 13:00+01', '{1,13,15,29,7,9}', 'manual', 'lotto', false, false, true),
    (a, 'test-q1-old2', '2026-12-04 13:00+01', '{2,13,15,29,7,9}', 'manual', 'lotto', false, false, true),
    (a, 'test-q1-old3', '2026-12-04 13:00+01', '{3,13,15,29,7,9}', 'manual', 'lotto', false, false, true);
  alter table public.bets enable trigger bets_ranked_trg;

  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';

  -- zwykły zapis przed losowaniem i edycje przed losowaniem – jak dotąd
  insert into public.bets (user_id, id, created_at, nums, method, base, plus, played)
    values (a, 'test-q1-new', now(), '{4,13,15,29,7,9}', 'manual', 'lotto', false, false);
  select ranked into r from public.bets where user_id = a and id = 'test-q1-new';
  res := res || jsonb_build_object('ok_nowy_zaklad_rankingowy', r);
  update public.bets set played = true, prize = 24 where user_id = a and id = 'test-q1-new';
  select ranked into r from public.bets where user_id = a and id = 'test-q1-new';
  res := res || jsonb_build_object('ok_przed_los_played_prize_bez_zmian', r);
  update public.bets set plus = true where user_id = a and id = 'test-q1-new';
  select ranked into r from public.bets where user_id = a and id = 'test-q1-new';
  res := res || jsonb_build_object('ok_przed_los_plus_bez_zmian', r);
  update public.bets set nums = '{5,13,15,29,7,9}' where user_id = a and id = 'test-q1-new';
  select ranked into r from public.bets where user_id = a and id = 'test-q1-new';
  res := res || jsonb_build_object('ok_zmiana_liczb_false_jak_dotad', not r);

  -- po losowaniu
  update public.bets set played = true where user_id = a and id = 'test-q1-old1';
  update public.bets set prize = 24 where user_id = a and id = 'test-q1-old1';
  select ranked into r from public.bets where user_id = a and id = 'test-q1-old1';
  res := res || jsonb_build_object('ok_po_los_played_prize_bez_zmian', r);
  update public.bets set plus = true where user_id = a and id = 'test-q1-old2';
  select ranked into r from public.bets where user_id = a and id = 'test-q1-old2';
  res := res || jsonb_build_object('ok_po_los_plus_false', not r);
  update public.bets set base = 'lottoplus' where user_id = a and id = 'test-q1-old3';
  select ranked into r from public.bets where user_id = a and id = 'test-q1-old3';
  res := res || jsonb_build_object('ok_po_los_base_false', not r);
  -- synchronizacja (upsert tych samych wartości) nie zdejmuje rankingu
  insert into public.bets (user_id, id, created_at, nums, method, base, plus, played, prize)
    values (a, 'test-q1-old1', '2026-12-04 13:00+01', '{1,13,15,29,7,9}', 'manual', 'lotto', false, true, 24)
    on conflict (user_id, id) do update set nums = excluded.nums, created_at = excluded.created_at, base = excluded.base,
      plus = excluded.plus, played = excluded.played, prize = excluded.prize;
  select ranked into r from public.bets where user_id = a and id = 'test-q1-old1';
  res := res || jsonb_build_object('ok_upsert_tych_samych_bez_zmian', r);

  -- push_subscribe
  begin perform public.push_subscribe(ep, k1, k2, false); ok := true; exception when others then ok := false; msg := sqlerrm; end;
  res := res || jsonb_build_object('ok_fcm_przyjety', ok);
  foreach u in array array['https://updates.push.services.mozilla.com/wpush/v2/test-q1', 'https://web.push.apple.com/test-q1',
                           'https://wns2-par02p.notify.windows.com/w/?token=test-q1'] loop
    begin perform public.push_subscribe(u || a, k1, k2, false); ok := true; exception when others then ok := false; end;
    res := res || jsonb_build_object('ok_przyjety_' || split_part(u, '/', 3), ok);
  end loop;
  foreach u in array array['https://dowolny.host/x', 'http://fcm.googleapis.com/x', 'https://fcm.googleapis.com.evil.example/x',
                           'https://evilpush.apple.com.example/x', 'https://notfcm.googleapis.com/x'] loop
    begin perform public.push_subscribe(u, k1, k2, false); ok := false; exception when others then ok := true; end;
    res := res || jsonb_build_object('ok_odmowa_' || split_part(u, '/', 3), ok);
  end loop;
  begin perform public.push_subscribe(ep, k1, k2, true); ok := true; exception when others then ok := false; end;
  res := res || jsonb_build_object('ok_odswiezenie_wlasnego',
    ok and (select hide_details and user_id = a from public.push_subscriptions where endpoint = ep));

  execute 'reset role';
  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  execute 'set local role authenticated';
  begin perform public.push_subscribe(ep, k1, k2, false); ok := false; exception when others then ok := true; msg := sqlerrm; end;
  execute 'reset role';
  res := res || jsonb_build_object('ok_przejecie_odmowa', ok and (select user_id = a from public.push_subscriptions where endpoint = ep),
                                   'komunikat_przejecia', msg);
  res := res || jsonb_build_object('ok_brak_wierszy_odmow',
    not exists (select 1 from public.push_subscriptions where endpoint like '%dowolny.host%' or endpoint like 'http:%' or endpoint like '%example/x'));
  raise exception 'WYNIK_TESTU %', res;
end $test$;
