-- Szybsze wyniki (27.12.2026): w noce losowań baza sama uruchamia automaty GitHuba, bo harmonogram GitHuba
-- często pomija przebiegi, a pg_cron działa punktualnie. Idempotentne – można uruchomić ponownie.
-- Test (cofany): supabase/automat_github_test.sql. Opis i wyłączanie: CLAUDE.md, „Uruchamianie automatu z bazy”.
--  1. gh_dispatch_log – dziennik uruchomień bez danych osobowych i bez tokenu; wpisy kasowane po 90 dniach.
--  2. github_dispatch(plik, wejścia) – wysyła polecenie uruchomienia do GitHuba. Tylko dwa pliki z listy na sztywno.
--     Token: Vault, sekret „github_dispatch_token” (fine-grained, tylko to repozytorium, Actions: write). Brak tokenu
--     = spokojny powrót. Token trafia wyłącznie do nagłówka wysyłki – nigdy do dziennika, wyniku ani komunikatu.
--  3. github_tick_decision(plik, chwila) – sama decyzja (nic nie wysyła; testowana dla dowolnej chwili).
--  4. github_tick(plik) – wywołuje ją pg_cron: decyzja, a potem wysyłka.
--     update-data.yml: noc losowania, od 22:12 do 2:00 czasu polskiego, dopóki w bazie brakuje wyników Lotto lub
--     Lotto Plus; najwyżej raz na 14 min i 16 razy na noc. monitor.yml: raz w noc losowania między 0:30 a 1:00.
--  5. Zadania pg_cron w wolnych minutach. Okna UTC obejmują zimę i lato – czas polski sprawdza funkcja.

-- 1. dziennik uruchomień
create table if not exists public.gh_dispatch_log (
  id          bigint generated always as identity primary key,
  workflow    text        not null,
  request_id  bigint,
  sent_at     timestamptz not null default now(),
  status_code integer                      -- 200/204 = przyjęte; 401/403/404 = token lub uprawnienia, 422 = złe wejścia; puste = brak odpowiedzi
);
create index if not exists gh_dispatch_log_sent on public.gh_dispatch_log (workflow, sent_at);
alter table public.gh_dispatch_log enable row level security;   -- bez polityk: nikt przez API
revoke all on table public.gh_dispatch_log from public, anon, authenticated;
revoke all on sequence public.gh_dispatch_log_id_seq from public, anon, authenticated;

-- przepisuje kody odpowiedzi GitHuba (pg_net trzyma je kilka godzin) i kasuje wpisy starsze niż 90 dni
create or replace function public.gh_dispatch_log_refresh() returns void
language plpgsql security definer set search_path = '' as $$
begin
  update public.gh_dispatch_log l set status_code = h.status_code
    from net._http_response h
   where l.status_code is null and h.id = l.request_id and h.status_code is not null
     and h.created between l.sent_at - interval '1 minute' and l.sent_at + interval '1 hour';
  delete from public.gh_dispatch_log where sent_at < now() - interval '90 days';
end $$;

-- 2. polecenie uruchomienia automatu
create or replace function public.github_dispatch(p_workflow text, p_inputs jsonb default '{}'::jsonb) returns text
language plpgsql security definer set search_path = '' as $$
declare
  v_token text;
  v_request bigint;
begin
  if p_workflow is null or p_workflow not in ('update-data.yml', 'monitor.yml') then
    return 'niedozwolony_plik';
  end if;
  select btrim(s.decrypted_secret, E' \t\r\n') into v_token
    from vault.decrypted_secrets s where s.name = 'github_dispatch_token';
  if coalesce(v_token, '') = '' then return 'brak_tokenu'; end if;

  v_request := net.http_post(
    url := 'https://api.github.com/repos/LottoBot1/lottobot1.github.io/actions/workflows/' || p_workflow || '/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', coalesce(p_inputs, '{}'::jsonb)),
    headers := jsonb_build_object('Authorization', 'Bearer ' || v_token,
                                  'Accept', 'application/vnd.github+json',
                                  'Content-Type', 'application/json',
                                  'X-GitHub-Api-Version', '2026-03-10',
                                  'User-Agent', 'typer49'),
    timeout_milliseconds := 30000);
  insert into public.gh_dispatch_log (workflow, request_id) values (p_workflow, v_request);
  return 'wyslano';
exception when others then
  -- tylko kod błędu: treść lub szczegóły mogłyby zawierać nagłówki z tokenem
  raise warning 'github_dispatch: błąd %', sqlstate;
  return 'blad';
end $$;

-- 3. decyzja: 'wyslij' albo powód, dla którego nic nie robimy
create or replace function public.github_tick_decision(p_workflow text, p_at timestamptz default now()) returns text
language plpgsql stable set search_path = '' as $$
declare
  v_local timestamp := p_at at time zone 'Europe/Warsaw';
  v_draw  timestamptz;      -- losowanie tej nocy (22:00 czasu polskiego)
  v_count integer;
  v_last  timestamptz;
begin
  if p_workflow is null or p_workflow not in ('update-data.yml', 'monitor.yml') then return 'niedozwolony_plik'; end if;
  if not public.draw_night(p_at) then return 'poza_noca'; end if;
  v_draw := public.draw_time_pl((v_local - interval '2 hours')::date);   -- noc trwa do 2:00
  select count(*), max(l.sent_at) into v_count, v_last
    from public.gh_dispatch_log l where l.workflow = p_workflow and l.sent_at >= v_draw;

  if p_workflow = 'monitor.yml' then
    if v_local::time < time '00:30' or v_local::time >= time '01:00' then return 'poza_oknem'; end if;
    if v_count > 0 then return 'juz_uruchomiony'; end if;
    return 'wyslij';
  end if;

  if p_at < v_draw + interval '12 minutes' then return 'za_wczesnie'; end if;
  if not public.draw_missing(p_at)
     and exists (select 1 from public.draws d where d.game = 'lottoplus' and d.draw_time >= v_draw) then
    return 'wyniki_sa';
  end if;
  if v_count >= 16 then return 'limit_nocy'; end if;
  if v_last > p_at - interval '14 minutes' then return 'niedawno'; end if;
  return 'wyslij';
end $$;

-- 4. wywoływane przez pg_cron
create or replace function public.github_tick(p_workflow text) returns text
language plpgsql security definer set search_path = '' as $$
declare v_decision text;
begin
  perform pg_advisory_xact_lock(hashtext('typer_github_tick'));   -- dwa wywołania naraz nie wyślą dwa razy
  perform public.gh_dispatch_log_refresh();
  v_decision := public.github_tick_decision(p_workflow, now());
  if v_decision <> 'wyslij' then return v_decision; end if;
  return public.github_dispatch(p_workflow,
    case when p_workflow = 'update-data.yml' then '{"tryb":"auto"}'::jsonb else '{}'::jsonb end);
end $$;

revoke all on function public.gh_dispatch_log_refresh()                  from public, anon, authenticated;
revoke all on function public.github_dispatch(text, jsonb)               from public, anon, authenticated;
revoke all on function public.github_tick_decision(text, timestamptz)    from public, anon, authenticated;
revoke all on function public.github_tick(text)                          from public, anon, authenticated;

-- 5. zadania pg_cron (UTC). Zajęte minuty: 2,12,…,52 · 5,35 · 10,40 · 12,42 oraz 3:17, 3:27, 3:37, 3:47.
do $$ begin
  perform cron.unschedule(jobid) from cron.job
    where jobname in ('typer-github-wyniki-a', 'typer-github-wyniki-b', 'typer-github-straznik', 'typer-github-log');
  -- wyniki: 22:14–1:59 czasu polskiego co 15 min (zimą 21:14–0:59 UTC, latem 20:14–23:59 UTC)
  perform cron.schedule('typer-github-wyniki-a', '14,29,44,59 20-23 * * 2,4,6', $c$select public.github_tick('update-data.yml')$c$);
  perform cron.schedule('typer-github-wyniki-b', '14,29,44,59 0 * * 3,5,0',     $c$select public.github_tick('update-data.yml')$c$);
  -- Strażnik: 0:37 czasu polskiego (zimą 23:37 UTC, latem 22:37 UTC)
  perform cron.schedule('typer-github-straznik', '37 22,23 * * 2,4,6',          $c$select public.github_tick('monitor.yml')$c$);
  -- kody odpowiedzi z ostatniej nocy i czyszczenie dziennika
  perform cron.schedule('typer-github-log',      '57 3 * * *',                  $c$select public.gh_dispatch_log_refresh()$c$);
end $$;

select 'OK: uruchamianie automatów GitHuba z bazy' as wynik;
