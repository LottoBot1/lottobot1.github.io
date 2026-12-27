#!/usr/bin/env python3
"""Strażnik Typer49 – sprawdza, czy wszystko działa, i alarmuje, gdy coś się zepsuło.

Uruchamiany przez GitHub Actions (.github/workflows/monitor.yml). Sprawdza:
  1. wyniki na stronie – najnowsze losowanie nie starsze niż 3,5 dnia, a 2,5 h po losowaniu
     z terminarza (wt/czw/sob 22:00) jego wyniki już są; numeracja na stronie bez dziur,
  2. automat wyników na GitHubie – ostatni przebieg zakończony bez błędu, a w noc losowania
     uruchomiła go baza (gdy nie, a wyniki przyszły późno – np. wygasł token GitHuba),
  3. bazę Supabase – ma te same wyniki co strona (najwyżej 8 h po losowaniu), ostatnie
     losowania w bazie bez dziur i z tymi samymi datami i liczbami co na stronie,
     i wysłała powiadomienia po losowaniu (najwyżej 3 h po losowaniu, bez nieudanych wysyłek),
  4. skrzynkę Gmail – hasło aplikacji działa (tylko logowanie, bez wysyłania; najwyżej raz na dobę).

Wynik trafia do healthchecks.io: „OK” albo „problem” z opisem po polsku – healthchecks.io
wysyła wtedy e-mail do właściciela. Gdy przez dobę nie przyjdzie żaden meldunek
(GitHub przestał działać), healthchecks.io też alarmuje. Przy problemie przebieg kończy się
błędem, więc GitHub dodatkowo wysyła swój e-mail.

Do bazy używany jest WYŁĄCZNIE publiczny klucz z config.js (anon / publishable).
Tylko standardowa biblioteka Pythona.
"""
from __future__ import annotations

import base64
import json
import os
import re
import smtplib
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://typer49.pl"
WARSAW = ZoneInfo("Europe/Warsaw")
GAME_NAMES = {"lotto": "Lotto", "lottoplus": "Lotto Plus"}

RESULTS_MAX_AGE = timedelta(days=3, hours=12)   # zwykła przerwa sob→wt to ok. 3 dni
DB_MAX_LAG = timedelta(hours=8)                  # od godziny losowania do wyników w bazie
PUSH_GRACE = timedelta(hours=3)                  # od godziny losowania do wysłanych powiadomień
SAME_NIGHT_GRACE = timedelta(hours=2, minutes=30)   # od losowania z terminarza do wyników na stronie
DRAW_WEEKDAYS = (1, 3, 5)                        # wtorek, czwartek, sobota (poniedziałek = 0)
DB_CHECK_ROWS = 20                               # ile ostatnich losowań z bazy porównujemy ze stroną
DISPATCH_GRACE = timedelta(minutes=60)           # wyniki później niż tyle po losowaniu = „późno”
DISPATCH_NIGHT = timedelta(hours=4)              # baza uruchamia automat od losowania do 2:00 czasu polskiego
DISPATCH_SINCE = "2026-12-29"                    # pierwsze losowanie po wdrożeniu supabase/automat_github.sql
HOLIDAY_NOTE = "Jeśli dziś lub wczoraj było święto, losowanie mogło zostać przesunięte."


# ---------------------------------------------------------------- logika (testy: tests/test_monitor.py)
def draw_instant(iso: str) -> datetime:
    """Godzina losowania: 22:00 czasu polskiego danego dnia (w UTC)."""
    y, m, d = map(int, iso.split("-"))
    return datetime(y, m, d, 22, 0, tzinfo=WARSAW).astimezone(timezone.utc)


def fmt_pl(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


def results_problem(game: str, latest: str | None, now: datetime) -> str | None:
    """Alarm, gdy najnowsze wyniki gry są starsze niż 3,5 dnia."""
    name = GAME_NAMES.get(game, game)
    if not latest:
        return f"Na stronie nie ma żadnych wyników {name}."
    age = now - draw_instant(latest)
    if age <= RESULTS_MAX_AGE:
        return None
    days = age.total_seconds() / 86400
    return (f"Brak nowych wyników {name} od {days:.1f} dnia (ostatnie: {fmt_pl(latest)}). "
            f"{HOLIDAY_NOTE} Jeśli nie – sprawdź automat wyników na GitHubie (zakładka Actions) "
            f"i czy źródło mbnet.com.pl działa.")


def expected_draw(now: datetime) -> str | None:
    """Data ostatniego losowania z terminarza (wt/czw/sob 22:00 czasu polskiego), od którego minęło 2,5 h."""
    today = now.astimezone(WARSAW).date()
    for i in range(8):
        day = today - timedelta(days=i)
        if day.weekday() in DRAW_WEEKDAYS and now - draw_instant(day.isoformat()) >= SAME_NIGHT_GRACE:
            return day.isoformat()
    return None


def missing_draw_problem(game: str, latest: str | None, now: datetime) -> str | None:
    """Alarm tej samej nocy: 2,5 h po losowaniu z terminarza jego wyników nadal nie ma na stronie.

    Gdy brak wyników trwa już ponad 3,5 dnia, alarmuje results_problem – tu nie powtarzamy.
    """
    exp = expected_draw(now)
    if not exp or not latest or latest >= exp or now - draw_instant(latest) > RESULTS_MAX_AGE:
        return None
    name = GAME_NAMES.get(game, game)
    return (f"Brak wyników {name} z losowania {fmt_pl(exp)} (22:00 czasu polskiego) – minęło ponad 2,5 h "
            f"(na stronie ostatnie: {fmt_pl(latest)}). {HOLIDAY_NOTE} Jeśli nie – sprawdź automat wyników "
            f"na GitHubie (zakładka Actions) i czy źródło mbnet.com.pl działa.")


def gaps(numbers: list[int]) -> list[tuple[int, int]]:
    """Dziury w numeracji: pary (poprzedni, następny), między którymi brakuje numerów."""
    s = sorted(set(numbers))
    return [(a, b) for a, b in zip(s, s[1:]) if b - a != 1]


def numbering_problem(game: str, site_draws: list, db_rows: list[dict] | None) -> str | None:
    """Alarm, gdy w numeracji losowań jest dziura (strona albo ostatnie losowania w bazie)
    albo gdy baza ma inną datę lub inne liczby niż strona dla tego samego numeru losowania."""
    name = GAME_NAMES.get(game, game)
    found: list[str] = []
    fmt_gaps = lambda g: ", ".join(f"po nr {a} jest nr {b}" for a, b in g[:3])  # noqa: E731
    site_gaps = gaps([d[0] for d in site_draws])
    if site_gaps:
        found.append(f"na stronie brakuje losowań ({fmt_gaps(site_gaps)})")
    if db_rows:
        db_gaps = gaps([r["no"] for r in db_rows])
        if db_gaps:
            found.append(f"w bazie brakuje losowań ({fmt_gaps(db_gaps)})")
        site = {d[0]: (d[1], sorted(d[2])) for d in site_draws}
        diff = [r["no"] for r in db_rows
                if r["no"] in site and (r["draw_date"], sorted(r["nums"])) != site[r["no"]]]
        if diff:
            found.append(f"baza ma inne dane niż strona dla losowań nr {', '.join(map(str, sorted(diff)[:5]))}")
    if not found:
        return None
    return (f"Numeracja {name}: " + "; ".join(found) + ". Wyniki w aplikacji, rankingu lub powiadomieniach "
            f"mogą być błędne. Sprawdź dane w repozytorium (data/{game}.json) i tabelę draws w Supabase.")


def db_problem(game: str, site_latest: str | None, db_latest: str | None, now: datetime) -> str | None:
    """Alarm, gdy baza nie ma wyników, które są na stronie, dłużej niż 8 h od losowania."""
    if not site_latest or (db_latest and db_latest >= site_latest):
        return None
    if now - draw_instant(site_latest) <= DB_MAX_LAG:
        return None                                   # baza pobiera wyniki co 30 min – jeszcze czekamy
    name = GAME_NAMES.get(game, game)
    have = fmt_pl(db_latest) if db_latest else "brak"
    return (f"Baza Supabase nie pobrała wyników {name} z {fmt_pl(site_latest)} (w bazie ostatnie: {have}). "
            f"Ranking się nie aktualizuje. Sprawdź w Supabase, czy projekt nie jest wstrzymany (Paused) "
            f"i czy działają zadania cron „typer-draws-…”.")


def parse_ts(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def push_problem(h: dict | None, now: datetime) -> str | None:
    """Alarm, gdy po losowaniu powiadomienia się nie wysłały (dane z push_health(), bez danych osób).

    Czekamy 3 h od losowania (wyniki zwykle są w bazie po ok. 1 h). Losowania starsze niż 4 dni
    pomijamy – wtedy i tak alarmuje sprawdzenie wyników.
    """
    if not h or not h.get("draw_time"):
        return None
    drawn = parse_ts(h["draw_time"])
    if now - drawn <= PUSH_GRACE or now - drawn > timedelta(days=4):
        return None
    when = fmt_pl(h["draw_date"])
    where = ("Sprawdź w Supabase: Edge Functions → powiadomienia → Logs oraz zadania cron "
             "„typer-draws-night-…” i „typer-push-check”.")
    if not h.get("started_at"):
        return f"Powiadomienia po losowaniu z {when} nie zostały uruchomione. {where}"
    if h.get("has_error"):
        return (f"Wysyłka powiadomień po losowaniu z {when} zakończyła się błędem "
                f"(próby: {h.get('attempts')}). {where}")
    if not h.get("finished_at") and now - parse_ts(h["started_at"]) > timedelta(minutes=30):
        return f"Wysyłka powiadomień po losowaniu z {when} nie zakończyła się. {where}"
    if h.get("finished_at") and (h.get("failed") or 0) > 0:
        return f"Część powiadomień po losowaniu z {when} nie dotarła: nieudane {h.get('failed')}. {where}"
    return None


def push_note(h: dict | None) -> str | None:
    """Informacja do raportu po udanej wysyłce. push_health() od v2.9.20 nie podaje liczby osób
    ani wysłanych powiadomień (Q1-08) – tylko czas, próby, nieudane i „był błąd”."""
    if not h or not h.get("finished_at"):
        return None
    return (f"Powiadomienia po losowaniu z {fmt_pl(h['draw_date'])}: wysyłka zakończona "
            f"(próby: {h.get('attempts')}, nieudane {h.get('failed') or 0}).")


REPORTS_MAX_AGE = timedelta(days=7)   # zasady grup: „Zgłoszenia sprawdzamy w ciągu 7 dni”


def reports_check(h: dict | None, now: datetime) -> tuple[str | None, str | None]:
    """Zgłoszenia treści w grupach (v2.9.25, dane z reports_health(): tylko liczba „nowe” i data najstarszego).

    Zwraca (alarm, informacja). Alarm, gdy najstarsze nierozpatrzone zgłoszenie ma ponad 7 dni."""
    n = int((h or {}).get("new_count") or 0)
    if n == 0:
        return None, "Zgłoszenia treści w grupach: brak nowych."
    oldest = parse_ts((h or {}).get("oldest_new"))
    info = f"Zgłoszenia treści w grupach: nowe {n} (najstarsze z {oldest.astimezone(WARSAW).strftime('%d.%m.%Y') if oldest else '?'})."
    if oldest and now - oldest > REPORTS_MAX_AGE:
        return (f"Zgłoszenie treści w grupie czeka ponad 7 dni (nowe: {n}). Rozpatrz je – instrukcja "
                f"w CLAUDE.md, sekcja „Moderacja”."), None
    return None, info + " Rozpatrz w ciągu 7 dni (CLAUDE.md, „Moderacja”)."


def workflow_problem(runs: list[dict]) -> str | None:
    """Alarm, gdy ostatni zakończony przebieg automatu wyników na main nie jest udany."""
    done = [r for r in runs if r.get("status") == "completed"]
    if not done:
        return None
    last = done[0]
    if last.get("conclusion") in ("success", "skipped", "cancelled"):
        return None
    return (f"Automat wyników na GitHubie zakończył się błędem ({last.get('conclusion')}). "
            f"Szczegóły: {last.get('html_url', 'zakładka Actions')}")


def dispatch_problem(latest: dict[str, str | None], updated: dict[str, str | None],
                     runs: list[dict] | None, now: datetime) -> str | None:
    """Alarm, gdy w noc losowania baza ani razu nie uruchomiła automatu wyników (workflow_dispatch),
    a wyniki przyszły później niż 60 min po losowaniu albo wcale (np. wygasły token GitHuba).

    latest / updated = {gra: data ostatniego losowania / czas zapisania pliku z wynikami} ze strony,
    runs = przebiegi update-data.yml (None = nie udało się ich odczytać – bez alarmu).
    """
    exp = expected_draw(now)
    if runs is None or not exp or exp < DISPATCH_SINCE:
        return None
    drawn = draw_instant(exp)

    def late(game: str) -> bool:
        have, saved = latest.get(game), parse_ts(updated.get(game))
        if not have or have > exp:                    # strona nie odpowiedziała albo ma już nowsze losowanie
            return False
        return have < exp or (saved is not None and saved - drawn > DISPATCH_GRACE)

    if not any(late(g) for g in GAME_NAMES):
        return None
    if any(r.get("event") == "workflow_dispatch" and r.get("created_at")
           and drawn <= parse_ts(r["created_at"]) <= drawn + DISPATCH_NIGHT for r in runs):
        return None
    return (f"W noc losowania {fmt_pl(exp)} baza ani razu nie uruchomiła automatu wyników na GitHubie, a wyników nie było "
            f"60 min po losowaniu. Najczęstszy powód: wygasł token GitHuba (sekret github_dispatch_token w Supabase "
            f"Vault). Co zrobić: CLAUDE.md, „Uruchamianie automatu z bazy”.")


ASSETLINKS = f"{SITE}/.well-known/assetlinks.json"
ANDROID_PACKAGE = "pl.typer49.app"
# Odciski SHA-256 (jawne): klucz podpisywania Google Play i klucz przesyłania. Zmiana klucza = zmiana tu i w assetlinks.json.
ANDROID_FINGERPRINTS = frozenset({
    "D7:C1:DB:8D:99:FA:F4:A0:27:24:E3:BA:AC:86:74:91:0D:03:C7:28:97:0F:CB:5D:9B:F4:98:C3:37:3F:32:AF",
    "CD:1A:3A:04:50:0D:71:69:7A:0D:CC:A0:33:C0:D6:CD:D3:D1:B1:EC:35:AA:8B:92:D2:AA:FC:67:04:95:A1:8B",
})


def assetlinks_problem(status: int | None, content_type: str, body: str) -> str | None:
    """Digital Asset Links dla aplikacji Android (Etap 6): plik musi być dostępny (200), jako JSON
    (application/json) i zawierać wpis aplikacji ANDROID_PACKAGE z oboma odciskami ANDROID_FINGERPRINTS."""
    where = f"Plik {ASSETLINKS}"
    if status != 200:
        return (f"{where} nie jest dostępny (HTTP {status}). Aplikacja z Google Play pokaże wtedy pasek adresu "
                f"– sprawdź, czy automat publikuje katalog .well-known.")
    if "application/json" not in (content_type or "").lower():
        return f"{where} ma zły typ ({content_type or 'brak'}) – Android wymaga application/json."
    try:
        data = json.loads(body)
    except ValueError:
        return f"{where} nie jest poprawnym JSON-em."
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        return f"{where} musi zawierać listę (np. [{{…}}])."
    found: set[str] = set()
    for entry in data:
        target, relation = entry.get("target"), entry.get("relation")
        if not isinstance(target, dict) or not isinstance(relation, list):
            continue
        prints = target.get("sha256_cert_fingerprints")
        if (target.get("namespace") == "android_app" and target.get("package_name") == ANDROID_PACKAGE
                and "delegate_permission/common.handle_all_urls" in relation and isinstance(prints, list)):
            found.update(str(x).upper() for x in prints)
    missing = ANDROID_FINGERPRINTS - found
    if missing:
        return (f"{where} nie potwierdza aplikacji {ANDROID_PACKAGE} (brakuje odcisków: {len(missing)} "
                f"z {len(ANDROID_FINGERPRINTS)}). Aplikacja z Google Play pokaże wtedy pasek adresu.")
    return None


DOCS_URL = f"{SITE}/CLAUDE.md"


def docs_problem(status: int | None) -> str | None:
    """Pliki *.md (dokumentacja repozytorium) nie są publikowane na stronie: CLAUDE.md musi dawać 404."""
    if status == 404:
        return None
    return (f"Plik {DOCS_URL} powinien zwracać 404, a zwraca HTTP {status}. Dokumentacja repozytorium (*.md) "
            f"trafiła na stronę – sprawdź krok „Złóż stronę” w automacie publikacji.")


# Kod bazy, skrypty i testy nie są publikowane na stronie (audyt 16.12.2026, NISKIE 10) – po jednym pliku z katalogu.
SOURCE_URLS = [f"{SITE}/supabase/schema.sql", f"{SITE}/scripts/update_data.py", f"{SITE}/tests/time.test.js"]


def sources_problem(statuses: dict[str, int | None]) -> str | None:
    """{adres: kod HTTP} → problem, gdy któryś plik z supabase/, scripts/ lub tests/ nie zwraca 404."""
    zle = [f"{url} (HTTP {code})" for url, code in statuses.items() if code != 404]
    if not zle:
        return None
    return (f"Pliki repozytorium, których nie publikujemy, są dostępne na stronie: {', '.join(zle)}. Powinny zwracać "
            f"404 – sprawdź krok „Złóż stronę” w automacie publikacji (usuwa supabase/, scripts/, tests/).")


def fetch_text(url: str, timeout: int = 30) -> tuple[int | None, str, str]:
    """(kod HTTP, Content-Type, treść); błąd HTTP nie jest wyjątkiem."""
    req = urllib.request.Request(url, headers={"User-Agent": "typer49-monitor", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "") if e.headers else "", ""


def key_is_public(key: str) -> bool:
    """Tylko klucz publiczny: nowy „publishable” albo stary JWT z rolą anon. Nigdy service_role / secret."""
    if not key:
        return False
    if key.startswith("sb_publishable_"):
        return True
    if key.startswith("sb_secret_"):
        return False
    try:
        part = key.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:
        return False
    return payload.get("role") == "anon"


def report(problems: list[str], notes: list[str]) -> str:
    when = datetime.now(WARSAW).strftime("%d.%m.%Y %H:%M")
    lines = [f"Strażnik Typer49 – {when} (czas polski)", ""]
    if problems:
        lines.append(f"PROBLEMY ({len(problems)}):")
        lines += [f"{i}. {p}" for i, p in enumerate(problems, 1)]
    else:
        lines.append("Wszystko działa.")
    if notes:
        lines += ["", "Informacje:"] + [f"- {n}" for n in notes]
    return "\n".join(lines)


# ---------------------------------------------------------------- sprawdzenia (sieć)
def get_json(url: str, headers: dict | None = None, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "typer49-monitor", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def site_data(game: str) -> dict:
    """Plik wyników ze strony: draws = [[nr, "RRRR-MM-DD", [6 liczb]], …], updated = czas zapisania."""
    return get_json(f"{SITE}/data/{game}.json?t={int(datetime.now().timestamp())}")


def supabase_config() -> tuple[str, str]:
    text = (ROOT / "config.js").read_text(encoding="utf-8")
    url = re.search(r"supabaseUrl:\s*'([^']+)'", text)
    key = re.search(r"supabaseKey:\s*'([^']+)'", text)
    return (url.group(1) if url else "", key.group(1) if key else "")


def db_latest(url: str, key: str, game: str) -> str | None:
    rows = get_json(f"{url}/rest/v1/draws?select=draw_date&game=eq.{game}&order=draw_date.desc&limit=1",
                    {"apikey": key, "Authorization": f"Bearer {key}"})
    return rows[0]["draw_date"] if rows else None


def db_recent(url: str, key: str, game: str) -> list[dict]:
    """Ostatnie losowania z bazy (kilkadziesiąt wierszy, tylko klucz publiczny)."""
    return get_json(f"{url}/rest/v1/draws?select=no,draw_date,nums&game=eq.{game}"
                    f"&order=no.desc&limit={DB_CHECK_ROWS}",
                    {"apikey": key, "Authorization": f"Bearer {key}"})


def push_health(url: str, key: str) -> dict | None:
    req = urllib.request.Request(f"{url}/rest/v1/rpc/push_health", data=b"{}", method="POST",
                                 headers={"apikey": key, "Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json", "User-Agent": "typer49-monitor"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rows = json.loads(r.read().decode("utf-8"))
    return rows[0] if rows else None


def reports_health(url: str, key: str) -> dict | None:
    req = urllib.request.Request(f"{url}/rest/v1/rpc/reports_health", data=b"{}", method="POST",
                                 headers={"apikey": key, "Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json", "User-Agent": "typer49-monitor"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rows = json.loads(r.read().decode("utf-8"))
    return rows[0] if rows else None


def workflow_runs(query: str = "per_page=5") -> list[dict] | None:
    """Ostatnie przebiegi automatu wyników na main; None = brak dostępu (np. uruchomienie z komputera)."""
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        return None
    data = get_json(f"https://api.github.com/repos/{repo}/actions/workflows/update-data.yml/runs?branch=main&{query}",
                    {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    return data.get("workflow_runs", [])


def gmail_login(user: str, password: str) -> None:
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, password)


def ping(url: str, ok: bool, text: str) -> None:
    target = url.rstrip("/") + ("" if ok else "/fail")
    req = urllib.request.Request(target, data=text.encode("utf-8"), method="POST",
                                 headers={"Content-Type": "text/plain; charset=utf-8", "User-Agent": "typer49-monitor"})
    for _ in range(3):
        try:
            urllib.request.urlopen(req, timeout=15).close()
            return
        except Exception as e:                       # noqa: BLE001
            err = e
    print(f"::warning::Nie udało się wysłać meldunku do healthchecks.io: {err}")


def main() -> int:
    now = datetime.now(timezone.utc)
    problems: list[str] = []
    notes: list[str] = []

    if os.environ.get("TEST_ALARM") == "true":
        problems.append("PRÓBNY ALARM – to tylko test. Jeśli czytasz ten e-mail, ostrzeżenia działają.")

    # 1. wyniki na stronie
    latest: dict[str, str | None] = {}
    draws: dict[str, list] = {}
    updated: dict[str, str | None] = {}
    for game in GAME_NAMES:
        try:
            data = site_data(game)
            draws[game] = data.get("draws") or []
            updated[game] = data.get("updated")
            latest[game] = max(d[1] for d in draws[game]) if draws[game] else None
            for p in (results_problem(game, latest[game], now), missing_draw_problem(game, latest[game], now)):
                if p:
                    problems.append(p)
        except Exception as e:                       # noqa: BLE001
            latest[game] = None
            problems.append(f"Nie da się pobrać wyników {GAME_NAMES[game]} ze strony {SITE} ({e}). "
                            f"Strona może nie działać – sprawdź ją w przeglądarce.")

    # 1a. Digital Asset Links (plik dla aplikacji Android)
    try:
        p = assetlinks_problem(*fetch_text(ASSETLINKS))
        if p:
            problems.append(p)
    except Exception as e:                           # noqa: BLE001
        notes.append(f"Nie udało się sprawdzić {ASSETLINKS} ({e}).")

    # 1b. Dokumentacja repozytorium (*.md) nie może być na stronie
    try:
        p = docs_problem(fetch_text(DOCS_URL)[0])
        if p:
            problems.append(p)
    except Exception as e:                           # noqa: BLE001
        notes.append(f"Nie udało się sprawdzić {DOCS_URL} ({e}).")

    # 1c. Kod bazy, skrypty i testy nie mogą być na stronie
    try:
        p = sources_problem({url: fetch_text(url)[0] for url in SOURCE_URLS})
        if p:
            problems.append(p)
    except Exception as e:                           # noqa: BLE001
        notes.append(f"Nie udało się sprawdzić plików supabase/, scripts/, tests/ na stronie ({e}).")

    # 2. automat wyników
    try:
        p = workflow_problem(workflow_runs() or [])
        if p:
            problems.append(p)
    except Exception as e:                           # noqa: BLE001
        notes.append(f"Nie udało się sprawdzić automatu wyników ({e}).")

    # 2a. czy w noc losowania automat uruchomiła baza (supabase/automat_github.sql)
    try:
        p = dispatch_problem(latest, updated, workflow_runs("event=workflow_dispatch&per_page=100"), now)
        if p:
            problems.append(p)
    except Exception as e:                           # noqa: BLE001
        notes.append(f"Nie udało się sprawdzić, czy baza uruchomiła automat wyników ({e}).")

    # 3. baza Supabase – tylko klucz publiczny
    url, key = supabase_config()
    if not url or not key:
        notes.append("Brak adresu lub klucza Supabase w config.js – pomijam sprawdzanie bazy.")
    elif not key_is_public(key):
        problems.append("Klucz w config.js NIE jest kluczem publicznym (anon/publishable). "
                        "Strażnik go nie użyje. Natychmiast usuń go z config.js i wygeneruj nowy w Supabase.")
    else:
        for game in GAME_NAMES:
            try:
                p = db_problem(game, latest.get(game), db_latest(url, key, game), now)
                if p:
                    problems.append(p)
                if game in draws:                    # strona odpowiedziała – porównujemy numerację
                    p = numbering_problem(game, draws[game], db_recent(url, key, game))
                    if p:
                        problems.append(p)
            except Exception as e:                   # noqa: BLE001
                problems.append(f"Baza Supabase nie odpowiada ({e}). Sprawdź w Supabase, czy projekt "
                                f"nie jest wstrzymany (Paused) – darmowy plan usypia bazę po 7 dniach bez ruchu.")
                break
        # 3a. powiadomienia po losowaniu (Etap 4, krok 3, część B)
        try:
            h = push_health(url, key)
            p = push_problem(h, now)
            if p:
                problems.append(p)
            elif push_note(h):
                notes.append(push_note(h))
        except Exception as e:                       # noqa: BLE001
            notes.append(f"Nie udało się sprawdzić powiadomień po losowaniu ({e}).")
        # 3b. zgłoszenia treści w grupach (v2.9.25) – tylko liczba i data, bez danych osób
        try:
            p, n = reports_check(reports_health(url, key), now)
            if p:
                problems.append(p)
            if n:
                notes.append(n)
        except Exception as e:                       # noqa: BLE001
            notes.append(f"Nie udało się sprawdzić zgłoszeń treści w grupach ({e}).")

    # 4. Gmail – tylko logowanie, najwyżej raz na dobę (pilnuje tego monitor.yml)
    if os.environ.get("CHECK_GMAIL") == "true":
        user, pw = os.environ.get("GMAIL_USER", ""), os.environ.get("GMAIL_PASSWORD", "")
        if not pw:
            notes.append("Nie ustawiono hasła aplikacji Gmail w GitHub Secrets – pomijam sprawdzanie e-maili.")
        else:
            # znacznik dla monitor.yml: dziś już była próba logowania – kolejny przebieg tego dnia pominie Gmaila
            (ROOT / ".gmail-checked").write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
            try:
                gmail_login(user, pw)
                notes.append("Logowanie do Gmaila: OK.")
            except smtplib.SMTPAuthenticationError:
                problems.append(f"Hasło aplikacji do skrzynki {user} nie działa (np. po zmianie hasła do Gmaila). "
                                f"E-maile z potwierdzeniem konta i resetem hasła prawdopodobnie NIE wychodzą. "
                                f"Utwórz nowe hasło aplikacji i wpisz je w Supabase (SMTP) oraz w GitHub Secrets.")
            except Exception as e:                   # noqa: BLE001
                notes.append(f"Nie udało się połączyć z Gmailem ({e}) – spróbuję jutro.")

    text = report(problems, notes)
    print(text)
    hc = os.environ.get("HC_PING_URL", "").strip()
    if hc:
        ping(hc, not problems, text)
    else:
        print("::warning::Brak HC_PING_URL w GitHub Secrets – meldunek do healthchecks.io nie został wysłany.")
    for p in problems:
        print(f"::error::{p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
