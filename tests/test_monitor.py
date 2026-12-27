"""Testy Strażnika (scripts/monitor.py) – progi alarmów, bez sieci.
Uruchomienie: python -m unittest discover -s tests -p "test_*.py"
"""
import base64
import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import monitor as M  # noqa: E402

UTC = timezone.utc


def at(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def jwt(payload: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'HS256'})}.{enc(payload)}.podpis"


class DrawInstant(unittest.TestCase):
    def test_22_czasu_polskiego_zima_i_lato(self):
        self.assertEqual(M.draw_instant("2026-11-17"), at("2026-11-17T21:00:00Z"))
        self.assertEqual(M.draw_instant("2026-07-14"), at("2026-07-14T20:00:00Z"))


class Results(unittest.TestCase):
    def test_zwykla_przerwa_sobota_wtorek_bez_alarmu(self):
        # sobota 14.11 22:00 → wtorek 17.11 tuż przed północą (wyniki jeszcze nie przyszły)
        self.assertIsNone(M.results_problem("lotto", "2026-11-14", at("2026-11-17T23:30:00Z")))

    def test_prog_3_5_dnia(self):
        last = "2026-11-14"                      # 14.11 21:00 UTC
        self.assertIsNone(M.results_problem("lotto", last, at("2026-11-18T09:00:00Z")))   # 3,5 dnia równo
        p = M.results_problem("lotto", last, at("2026-11-18T09:01:00Z"))
        self.assertIsNotNone(p)

    def test_tresc_alarmu_ze_swietem(self):
        p = M.results_problem("lottoplus", "2026-12-19", at("2026-12-27T08:00:00Z"))
        self.assertIn("Lotto Plus", p)
        self.assertIn("19.12.2026", p)
        self.assertIn("Jeśli dziś lub wczoraj było święto, losowanie mogło zostać przesunięte", p)

    def test_brak_wynikow(self):
        self.assertIsNotNone(M.results_problem("lotto", None, at("2026-11-18T09:00:00Z")))


class SameNight(unittest.TestCase):
    # sobota 21.11.2026: losowanie 22:00 czasu polskiego = 21:00 UTC; nocny Strażnik 23:30 UTC
    def test_oczekiwane_losowanie(self):
        self.assertEqual(M.expected_draw(at("2026-11-21T23:30:00Z")), "2026-11-21")
        self.assertEqual(M.expected_draw(at("2026-11-21T23:29:00Z")), "2026-11-19")   # 2 h 29 min – jeszcze nie
        self.assertEqual(M.expected_draw(at("2026-11-21T23:00:00Z")), "2026-11-19")   # przed 2,5 h
        self.assertEqual(M.expected_draw(at("2026-11-23T10:00:00Z")), "2026-11-21")   # poniedziałek

    def test_lato_23_30_utc_to_1_30_czasu_polskiego(self):
        # wtorek 14.07.2026: losowanie 20:00 UTC, nocny Strażnik 23:30 UTC = 3,5 h później
        self.assertEqual(M.expected_draw(at("2026-07-14T23:30:00Z")), "2026-07-14")

    def test_wyniki_sa_bez_alarmu(self):
        self.assertIsNone(M.missing_draw_problem("lotto", "2026-11-21", at("2026-11-21T23:30:00Z")))

    def test_brak_wynikow_tej_nocy(self):
        p = M.missing_draw_problem("lottoplus", "2026-11-19", at("2026-11-21T23:30:00Z"))
        self.assertIn("Lotto Plus", p)
        self.assertIn("21.11.2026", p)
        self.assertIn("Jeśli dziś lub wczoraj było święto, losowanie mogło zostać przesunięte", p)

    def test_przed_2_5_h_bez_alarmu(self):
        self.assertIsNone(M.missing_draw_problem("lotto", "2026-11-19", at("2026-11-21T23:00:00Z")))

    def test_po_3_5_dnia_alarmuje_tylko_results_problem(self):
        now = at("2026-11-21T23:30:00Z")
        self.assertIsNone(M.missing_draw_problem("lotto", "2026-11-14", now))
        self.assertIsNotNone(M.results_problem("lotto", "2026-11-14", now))

    def test_brak_danych(self):
        self.assertIsNone(M.missing_draw_problem("lotto", None, at("2026-11-21T23:30:00Z")))


class Numbering(unittest.TestCase):
    SITE = [[1, "2026-11-14", [1, 2, 3, 4, 5, 6]], [2, "2026-11-17", [7, 8, 9, 10, 11, 12]],
            [3, "2026-11-19", [13, 14, 15, 16, 17, 18]], [4, "2026-11-21", [21, 25, 30, 36, 43, 44]]]

    def db(self, *rows):
        return [{"no": n, "draw_date": d, "nums": x} for n, d, x in rows]

    def test_wszystko_zgodne(self):
        rows = self.db(*[tuple(r) for r in reversed(self.SITE)])
        self.assertIsNone(M.numbering_problem("lotto", self.SITE, rows))

    def test_baza_w_tyle_to_nie_dziura(self):
        rows = self.db(*[tuple(r) for r in reversed(self.SITE[:3])])
        self.assertIsNone(M.numbering_problem("lotto", self.SITE, rows))

    def test_kolejnosc_liczb_bez_znaczenia(self):
        rows = self.db((4, "2026-11-21", [44, 43, 36, 30, 25, 21]))
        self.assertIsNone(M.numbering_problem("lotto", self.SITE, rows))

    def test_dziura_na_stronie(self):
        site = [self.SITE[0], self.SITE[1], self.SITE[3]]
        p = M.numbering_problem("lotto", site, None)
        self.assertIn("na stronie brakuje", p)
        self.assertIn("po nr 2 jest nr 4", p)

    def test_dziura_w_bazie(self):
        rows = self.db(tuple(self.SITE[3]), tuple(self.SITE[1]))
        p = M.numbering_problem("lottoplus", self.SITE, rows)
        self.assertIn("Lotto Plus", p)
        self.assertIn("w bazie brakuje", p)

    def test_inne_liczby_lub_data_w_bazie(self):
        rows = self.db((4, "2026-11-21", [21, 25, 30, 36, 43, 45]), (3, "2026-11-20", [13, 14, 15, 16, 17, 18]))
        p = M.numbering_problem("lotto", self.SITE, rows)
        self.assertIn("inne dane", p)
        self.assertIn("nr 3, 4", p)

    def test_prawdziwe_pliki_z_repozytorium_bez_dziur(self):
        for game in M.GAME_NAMES:
            data = json.loads((Path(M.ROOT) / "data" / f"{game}.json").read_text(encoding="utf-8"))
            self.assertIsNone(M.numbering_problem(game, data["draws"], None), game)


class Database(unittest.TestCase):
    def test_baza_aktualna(self):
        self.assertIsNone(M.db_problem("lotto", "2026-11-17", "2026-11-17", at("2026-11-19T08:00:00Z")))

    def test_baza_chwile_w_tyle_bez_alarmu(self):
        # losowanie 17.11 21:00 UTC, po 7 h baza może jeszcze czekać
        self.assertIsNone(M.db_problem("lotto", "2026-11-17", "2026-11-14", at("2026-11-18T04:00:00Z")))

    def test_baza_w_tyle_ponad_8_h(self):
        p = M.db_problem("lotto", "2026-11-17", "2026-11-14", at("2026-11-18T05:30:00Z"))
        self.assertIn("17.11.2026", p)
        self.assertIn("14.11.2026", p)

    def test_pusta_baza(self):
        self.assertIn("brak", M.db_problem("lotto", "2026-11-17", None, at("2026-11-19T08:00:00Z")))

    def test_brak_wynikow_na_stronie_to_nie_problem_bazy(self):
        self.assertIsNone(M.db_problem("lotto", None, None, at("2026-11-19T08:00:00Z")))


class Workflow(unittest.TestCase):
    def test_udany(self):
        self.assertIsNone(M.workflow_problem([{"status": "completed", "conclusion": "success"}]))

    def test_nieudany(self):
        p = M.workflow_problem([{"status": "completed", "conclusion": "failure", "html_url": "https://x/1"}])
        self.assertIn("https://x/1", p)

    def test_w_trakcie_liczy_sie_ostatni_zakonczony(self):
        runs = [{"status": "in_progress"}, {"status": "completed", "conclusion": "success"}]
        self.assertIsNone(M.workflow_problem(runs))
        runs = [{"status": "queued"}, {"status": "completed", "conclusion": "failure"}]
        self.assertIsNotNone(M.workflow_problem(runs))

    def test_brak_przebiegow(self):
        self.assertIsNone(M.workflow_problem([]))


class Dispatch(unittest.TestCase):
    """Uruchamianie automatu wyników z bazy (supabase/automat_github.sql)."""
    # wtorek 29.12.2026: losowanie 21:00 UTC; Strażnik 0:37 czasu polskiego = 23:37 UTC
    NOW = at("2026-12-29T23:37:00Z")

    def check(self, runs, saved="2026-12-29T23:20:00Z", have="2026-12-29", now=None, plus=None):
        plus = plus or (have, saved)
        return M.dispatch_problem({"lotto": have, "lottoplus": plus[0]}, {"lotto": saved, "lottoplus": plus[1]},
                                  runs, now or self.NOW)

    def run_at(self, when, event="workflow_dispatch"):
        return {"event": event, "created_at": when}

    def test_pozne_wyniki_bez_uruchomienia_alarm(self):
        p = self.check([])
        self.assertIn("29.12.2026", p)
        self.assertIn("github_dispatch_token", p)
        self.assertIn("Uruchamianie automatu z bazy", p)

    def test_brak_wynikow_bez_uruchomienia_alarm(self):
        self.assertIsNotNone(self.check([], saved="2026-12-26T23:29:38Z", have="2026-12-26"))

    def test_pozny_tylko_lotto_plus_alarm(self):
        self.assertIsNotNone(self.check([], saved="2026-12-29T21:20:00Z", plus=("2026-12-29", "2026-12-29T22:30:00Z")))

    def test_prog_60_minut(self):
        self.assertIsNone(self.check([], saved="2026-12-29T22:00:00Z"))
        self.assertIsNotNone(self.check([], saved="2026-12-29T22:00:01Z"))

    def test_bylo_uruchomienie_bez_alarmu(self):
        self.assertIsNone(self.check([self.run_at("2026-12-29T21:14:03Z")]))

    def test_uruchomienie_poza_noca_i_harmonogram_sie_nie_licza(self):
        runs = [self.run_at("2026-12-27T12:00:00Z"), self.run_at("2026-12-30T01:00:01Z"),
                self.run_at("2026-12-29T21:20:00Z", "schedule")]
        self.assertIsNotNone(self.check(runs, now=at("2026-12-30T06:30:00Z")))

    def test_losowania_sprzed_wdrozenia_bez_alarmu(self):
        self.assertIsNone(self.check([], saved="2026-12-26T23:29:38Z", have="2026-12-26", now=at("2026-12-27T12:00:00Z")))

    def test_brak_danych_bez_alarmu(self):
        self.assertIsNone(self.check(None))
        self.assertIsNone(M.dispatch_problem({}, {}, [], self.NOW))
        self.assertIsNone(self.check([], saved=None))

    def test_lato(self):
        # wtorek 13.07.2027: losowanie 20:00 UTC, uruchomienie 22:14 czasu polskiego = 20:14 UTC
        now, late = at("2027-07-13T23:30:00Z"), "2027-07-13T21:30:00Z"
        self.assertIsNotNone(self.check([], saved=late, have="2027-07-13", now=now))
        self.assertIsNone(self.check([self.run_at("2027-07-13T20:14:00Z")], saved=late, have="2027-07-13", now=now))


class UpdateWorkflow(unittest.TestCase):
    """update-data.yml: wejście „tryb” i warunek publikacji."""
    WF = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "update-data.yml").read_text(encoding="utf-8")

    @staticmethod
    def evaluate(expr, event, tryb="", schedule="", changed="false", ref="refs/heads/main", result="success"):
        """Wyrażenie GitHuba → Python (te same operatory: &&, ||, !, ==, !=)."""
        names = {"github.event_name": event, "inputs.tryb": tryb, "github.event.schedule": schedule,
                 "needs.update-data.outputs.changed": changed, "needs.update-data.result": result, "github.ref": ref}
        for k in sorted(names, key=len, reverse=True):
            expr = expr.replace(k, repr(names[k]))
        expr = expr.replace("always()", "True").replace("&&", " and ").replace("||", " or ")
        expr = re.sub(r"!(?!=)", " not ", expr)
        return eval(" ".join(expr.split()), {"__builtins__": {}})   # noqa: S307 – tekst z naszego repozytorium

    def mode(self, *a, **kw):
        return self.evaluate(re.search(r"UPDATE_MODE: \$\{\{(.+?)\}\}", self.WF).group(1), *a, **kw)

    def deploy(self, *a, **kw):
        return bool(self.evaluate(re.search(r"\n  deploy:.*?\n    if: >-\n(.*?)\n    runs-on:", self.WF, re.S).group(1), *a, **kw))

    def test_tryb_pobierania(self):
        self.assertEqual(self.mode("push"), "push")
        self.assertEqual(self.mode("schedule", schedule="0 12 * * *"), "full")
        self.assertEqual(self.mode("schedule", schedule="5,20,35,50 20-23 * * 2,4,6"), "auto")
        self.assertEqual(self.mode("workflow_dispatch", tryb="full"), "full")
        self.assertEqual(self.mode("workflow_dispatch", tryb="auto"), "auto")
        self.assertEqual(self.mode("workflow_dispatch"), "full")

    def test_publikacja(self):
        for changed, expected in (("false", False), ("true", True)):
            self.assertIs(self.deploy("schedule", changed=changed), expected)
            self.assertIs(self.deploy("workflow_dispatch", tryb="auto", changed=changed), expected)
            self.assertTrue(self.deploy("push", changed=changed))
            self.assertTrue(self.deploy("workflow_dispatch", tryb="full", changed=changed))
        self.assertFalse(self.deploy("push", ref="refs/heads/robocza"))
        self.assertFalse(self.deploy("push", result="failure"))

    def test_wejscie_tryb_i_harmonogram_zapasowy(self):
        self.assertRegex(self.WF, r"tryb:\n\s+description: .+\n\s+type: choice\n\s+options:\n\s+- full\n\s+- auto\n\s+default: full")
        self.assertIn('- cron: "5,20,35,50 20-23 * * 2,4,6"', self.WF)


class PublicKeyOnly(unittest.TestCase):
    def test_klucz_anon(self):
        self.assertTrue(M.key_is_public(jwt({"role": "anon", "ref": "x"})))

    def test_klucz_service_role_odrzucony(self):
        self.assertFalse(M.key_is_public(jwt({"role": "service_role", "ref": "x"})))

    def test_nowe_klucze(self):
        self.assertTrue(M.key_is_public("sb_publishable_abc123"))
        self.assertFalse(M.key_is_public("sb_secret_abc123"))

    def test_smieci(self):
        for k in ["", "abc", "a.b.c", None]:
            self.assertFalse(M.key_is_public(k or ""))

    def test_klucz_z_config_js_jest_publiczny(self):
        url, key = M.supabase_config()
        self.assertTrue(url.startswith("https://"))
        self.assertTrue(M.key_is_public(key))


class Push(unittest.TestCase):
    # losowanie czw 19.11.2026 22:00 czasu polskiego = 21:00 UTC
    BASE = {"draw_no": 7300, "draw_date": "2026-11-19", "draw_time": "2026-11-19T21:00:00+00:00"}

    def h(self, **kw):
        return {**self.BASE, "started_at": None, "finished_at": None, "attempts": None, "has_error": None, **kw}

    def test_przed_uplywem_3_h_bez_alarmu(self):
        self.assertIsNone(M.push_problem(self.h(), at("2026-11-20T00:00:00Z")))

    def test_nie_uruchomione(self):
        p = M.push_problem(self.h(), at("2026-11-20T01:15:00Z"))
        self.assertIn("nie zostały uruchomione", p)
        self.assertIn("19.11.2026", p)

    def test_udane(self):
        ok = self.h(started_at="2026-11-19T22:10:00+00:00", finished_at="2026-11-19T22:10:20+00:00",
                    attempts=1, has_error=False, failed=0)
        self.assertIsNone(M.push_problem(ok, at("2026-11-20T01:15:00Z")))

    def test_blad(self):
        bad = self.h(started_at="2026-11-19T22:10:00+00:00", finished_at="2026-11-19T22:10:20+00:00",
                     attempts=3, has_error=True)
        self.assertIn("błędem", M.push_problem(bad, at("2026-11-20T01:15:00Z")))

    def test_niezakonczone(self):
        hang = self.h(started_at="2026-11-19T23:00:00+00:00", attempts=1, has_error=False)
        self.assertIsNone(M.push_problem(hang, at("2026-11-19T23:50:00Z")))     # przed 3 h
        self.assertIn("nie zakończyła", M.push_problem(hang, at("2026-11-20T01:15:00Z")))

    def test_nieudane_wysylki(self):
        part = self.h(started_at="2026-11-19T22:10:00+00:00", finished_at="2026-11-19T22:10:20+00:00",
                      attempts=1, has_error=False, failed=2)
        p = M.push_problem(part, at("2026-11-20T01:15:00Z"))
        self.assertIn("nieudane 2", p)
        self.assertIn("19.11.2026", p)

    def test_informacja_bez_liczby_osob(self):
        ok = self.h(started_at="2026-11-19T22:10:00+00:00", finished_at="2026-11-19T22:10:20+00:00",
                    attempts=1, has_error=False, failed=0)
        n = M.push_note(ok)
        self.assertIn("19.11.2026", n)
        self.assertIn("nieudane 0", n)
        self.assertNotIn("osoby", n)
        self.assertNotIn("None", n)
        self.assertIsNone(M.push_note(self.h()))
        self.assertIsNone(M.push_note(None))

    def test_stare_losowanie_i_brak_danych(self):
        self.assertIsNone(M.push_problem(self.h(), at("2026-11-24T22:00:00Z")))
        self.assertIsNone(M.push_problem(None, at("2026-11-20T01:15:00Z")))


class Report(unittest.TestCase):
    def test_raport(self):
        self.assertIn("Wszystko działa", M.report([], []))
        r = M.report(["A", "B"], ["info"])
        self.assertIn("PROBLEMY (2)", r)
        self.assertIn("1. A", r)
        self.assertIn("- info", r)


class AssetLinks(unittest.TestCase):
    """Plik .well-known/assetlinks.json dla aplikacji Android (v2.9.21)."""
    J = "application/json; charset=utf-8"

    def body(self, package="pl.typer49.app", prints=None, relation="delegate_permission/common.handle_all_urls"):
        return json.dumps([{"relation": [relation],
                            "target": {"namespace": "android_app", "package_name": package,
                                       "sha256_cert_fingerprints":
                                           sorted(M.ANDROID_FINGERPRINTS) if prints is None else prints}}])

    def test_oba_odciski_bez_alarmu(self):
        self.assertEqual(len(M.ANDROID_FINGERPRINTS), 2)
        self.assertIsNone(M.assetlinks_problem(200, self.J, self.body()))

    def test_pusta_lista_alarm(self):
        self.assertIn("2 z 2", M.assetlinks_problem(200, self.J, "[]"))

    def test_brak_jednego_odcisku_alarm(self):
        p = M.assetlinks_problem(200, self.J, self.body(prints=sorted(M.ANDROID_FINGERPRINTS)[:1]))
        self.assertIn("1 z 2", p)

    def test_zly_pakiet_relacja_albo_ksztalt_alarm(self):
        for b in (self.body(package="pl.inny.app"), self.body(relation="inna"), self.body(prints="AA:BB"),
                  '[{"target": "x", "relation": null}]', "[{}]"):
            self.assertIn("2 z 2", M.assetlinks_problem(200, self.J, b))

    def test_brak_pliku(self):
        p = M.assetlinks_problem(404, "text/html", "")
        self.assertIn("HTTP 404", p)
        self.assertIn(".well-known", p)

    def test_brak_odpowiedzi(self):
        self.assertIn("HTTP None", M.assetlinks_problem(None, "", ""))

    def test_zly_typ(self):
        self.assertIn("application/json", M.assetlinks_problem(200, "text/html", "[]"))

    def test_zly_json(self):
        self.assertIn("JSON", M.assetlinks_problem(200, self.J, "<html>"))

    def test_nie_lista(self):
        self.assertIn("listę", M.assetlinks_problem(200, self.J, "{}"))
        self.assertIn("listę", M.assetlinks_problem(200, self.J, "[1]"))

    def test_plik_w_repozytorium_poprawny(self):
        body = (Path(__file__).resolve().parent.parent / ".well-known" / "assetlinks.json").read_text(encoding="utf-8")
        self.assertIsNone(M.assetlinks_problem(200, self.J, body))


class DocsTest(unittest.TestCase):
    """Pliki *.md nie są publikowane na stronie – CLAUDE.md musi zwracać 404."""

    def test_404_bez_alarmu(self):
        self.assertIsNone(M.docs_problem(404))

    def test_plik_dostepny_alarm(self):
        p = M.docs_problem(200)
        self.assertIn("CLAUDE.md", p)
        self.assertIn("HTTP 200", p)

    def test_inny_kod_alarm(self):
        self.assertIn("HTTP 500", M.docs_problem(500))
        self.assertIn("HTTP None", M.docs_problem(None))

    def test_automat_usuwa_pliki_md(self):
        wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "update-data.yml").read_text(encoding="utf-8")
        self.assertIn("find _site -type f -name '*.md' -delete", wf)


class SourcesTest(unittest.TestCase):
    """supabase/, scripts/, tests/ nie są publikowane na stronie – Strażnik: 404 (audyt 16.12.2026, NISKIE 10)."""

    def test_wszystkie_404_bez_alarmu(self):
        self.assertIsNone(M.sources_problem({u: 404 for u in M.SOURCE_URLS}))

    def test_plik_dostepny_alarm(self):
        st = {u: 404 for u in M.SOURCE_URLS}
        st[M.SOURCE_URLS[0]] = 200
        p = M.sources_problem(st)
        self.assertIn("supabase/schema.sql (HTTP 200)", p)
        self.assertIn("Złóż stronę", p)
        self.assertIn("HTTP None", M.sources_problem({M.SOURCE_URLS[1]: None}))

    def test_sprawdzane_katalogi(self):
        for d in ("/supabase/", "/scripts/", "/tests/"):
            self.assertTrue(any(d in u for u in M.SOURCE_URLS), d)
        self.assertFalse(any("/promo/" in u for u in M.SOURCE_URLS))   # promo/ zostaje na stronie

    def test_automat_usuwa_katalogi(self):
        wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "update-data.yml").read_text(encoding="utf-8")
        self.assertIn("rm -rf _site/supabase _site/scripts _site/tests", wf)
        self.assertNotIn("_site/promo", wf)


if __name__ == "__main__":
    unittest.main()


class Reports(unittest.TestCase):
    """v2.9.25: zgłoszenia treści w grupach (reports_health)."""
    NOW = datetime(2026, 12, 15, 6, 30, tzinfo=timezone.utc)

    def test_brak_zgloszen(self):
        p, n = M.reports_check({"new_count": 0, "oldest_new": None}, self.NOW)
        self.assertIsNone(p)
        self.assertIn("brak nowych", n)
        self.assertEqual(M.reports_check(None, self.NOW)[0], None)

    def test_nowe_ponizej_7_dni_tylko_informacja(self):
        p, n = M.reports_check({"new_count": 2, "oldest_new": "2026-12-10T10:00:00+00:00"}, self.NOW)
        self.assertIsNone(p)
        self.assertIn("nowe 2", n)
        self.assertIn("10.12.2026", n)

    def test_najstarsze_ponad_7_dni_alarm(self):
        p, n = M.reports_check({"new_count": 1, "oldest_new": "2026-12-07T06:00:00Z"}, self.NOW)
        self.assertIn("ponad 7 dni", p)
        self.assertIn("Moderacja", p)
        self.assertIsNone(n)
