"""Testy hooków Claude Code: scripts/hooks/straz_git.py, pliki_krytyczne.py, recenzent_bash.py.

Fałszywe sekrety są składane w kodzie z kawałków, żeby sam plik testów nie wyglądał jak sekret
(i nie zatrzymał go strażnik przy commicie).
"""
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "scripts" / "hooks"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HOOKS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


G = load("straz_git")
P = load("pliki_krytyczne")
R = load("recenzent_bash")


def b64(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def fake_jwt(role):
    return ".".join([b64({"alg": "HS256", "typ": "JWT"}), b64({"iss": "supabase", "role": role}), "x" * 43])


FAKE = {
    "stripe": "sk_" + "live_" + "TEST" + "0" * 20,
    "stripe_test": "sk_" + "test_" + "abc" + "1" * 20,
    "restricted": "rk_" + "live_" + "Z" * 24,
    "pem": "-" * 5 + "BEGIN " + "RSA " + "PRIVATE KEY" + "-" * 5,
    "pem_ec": "-" * 5 + "BEGIN " + "PRIVATE KEY" + "-" * 5,
    "ghp": "gh" + "p_" + "A1" * 18,
    "pat": "github" + "_pat_" + "B2" * 15,
    "aws": "AK" + "IA" + "ABCDEFGHIJ234567",
    "service": fake_jwt("service" + "_role"),
}


class SekretyTest(unittest.TestCase):
    def test_wykrywa_sekrety(self):
        for name, value in FAKE.items():
            with self.subTest(name=name):
                self.assertIsNotNone(G.znajdz_sekret(f"const k = '{value}';"))

    def test_dozwolone_jawne_wartosci(self):
        cfg = (ROOT / "config.js").read_text(encoding="utf-8")
        for line in cfg.splitlines():          # klucz anon i publiczny VAPID z config.js
            self.assertIsNone(G.znajdz_sekret(line), line[:40])
        self.assertIsNone(G.znajdz_sekret(fake_jwt("anon")))
        self.assertIsNone(G.znajdz_sekret("sb_publishable_" + "x" * 30))
        for f in (ROOT / ".well-known" / "assetlinks.json", ROOT / "scripts" / "monitor.py"):
            for line in f.read_text(encoding="utf-8").splitlines():
                self.assertIsNone(G.znajdz_sekret(line), f"{f.name}: {line[:40]}")

    def test_slowo_service_role_bez_klucza_przechodzi(self):
        self.assertIsNone(G.znajdz_sekret("# klucz service_role istnieje tylko w funkcji"))

    def test_pliki_z_kluczami(self):
        for p in ("android/upload.jks", "x.keystore", ".env", ".env.local", "a/.ENV.production"):
            with self.subTest(p=p):
                self.assertIsNotNone(G.zly_plik(p))
        for p in ("app.js", "docs/environment.md", "keystore-notes.txt"):
            with self.subTest(p=p):
                self.assertIsNone(G.zly_plik(p))

    def test_skanuje_tylko_dodane_linie(self):
        diff = f"+++ b/a.js\n-old {FAKE['stripe']}\n+nowa linia\n+++ b/b.js\n+k = '{FAKE['aws']}'\n"
        self.assertEqual(G.skanuj_diff(diff), [("b.js", "klucz AWS (AKIA…)")])

    def test_skrypt_nie_wykrywa_samego_siebie(self):
        for f in HOOKS.glob("*.py"):
            for line in f.read_text(encoding="utf-8").splitlines():
                self.assertIsNone(G.znajdz_sekret(line), f"{f.name}: {line[:40]}")


class ZawszeBlokujTest(unittest.TestCase):
    def blok(self, cmd):
        return G.decyzja(cmd, str(ROOT))

    def test_blokuje(self):
        for cmd in ("git push --force origin main", "git push -f", "git push origin main -f",
                    "git push --force-with-lease origin x", "git push origin +main",
                    "git push origin HEAD:last-good", "git push origin --delete last-good",
                    "git reset --hard HEAD~1", "git clean -fd", "git clean --force",
                    "git branch -D stara", "git branch --delete --force stara",
                    "cd repo && git -C . push --force", "git status; git reset --hard"):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(self.blok(cmd))

    def test_przepuszcza(self):
        for cmd in ("git status", "git log --oneline -3", "git reset HEAD plik.js", "git clean -n",
                    "git branch -d scalona", "git push --delete origin porzadek-md", "git fetch --prune",
                    "echo git", "ls -la"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.blok(cmd))


class RepoTest(unittest.TestCase):
    """Commit i push w tymczasowym repo poza projektem."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="typer49-hooki-")
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def git(self, *a):
        subprocess.run(["git", *a], cwd=self.d, capture_output=True, check=True)

    def write(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")

    def test_commit_z_sekretem_zablokowany(self):
        self.write("plik.js", f"const k = '{FAKE['stripe']}';\n")
        self.git("add", "plik.js")
        powod = G.decyzja('git commit -m "x"', self.d)
        self.assertIn("plik.js", powod)
        self.assertNotIn(FAKE["stripe"], powod)          # sekret nie trafia do komunikatu

    def test_commit_z_kluczem_anon_przechodzi(self):
        self.write("plik.js", f"const anonKey = '{fake_jwt('anon')}';\n")
        self.git("add", "plik.js")
        self.assertIsNone(G.decyzja('git commit -m "x"', self.d))

    def test_commit_z_add_w_tym_samym_poleceniu(self):
        self.write("nowy.js", f"k = '{FAKE['ghp']}'\n")
        self.assertIsNotNone(G.decyzja("git add nowy.js && git commit -m x", self.d))
        self.assertIsNone(G.decyzja('git commit -m "x"', self.d))   # bez add: nic w stage

    def test_commit_pliku_keystore(self):
        self.write("upload.jks", "binarne")
        self.git("add", "upload.jks")
        self.assertIn("keystore", G.decyzja("git commit -m x", self.d))

    def test_push_niewyslanych_commitow(self):
        self.write("a.js", "ok\n")
        self.git("add", "a.js")
        self.git("commit", "-q", "-m", "ok")
        self.assertIsNone(G.decyzja("git push origin HEAD", self.d))
        self.write("b.js", f"x = '{FAKE['pem']}'\n")
        self.git("add", "b.js")
        self.git("commit", "-q", "-m", "zly")
        self.assertIn("b.js", G.decyzja("git push origin HEAD", self.d))


class KatalogIBledyTest(unittest.TestCase):
    """cd w poleceniu (Git Bash na Windows: /c/...) i blokada przy błędzie sprawdzania."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="typer49-hooki-cd-")
        for a in (("init", "-q"), ("config", "user.name", "t"), ("config", "user.email", "t@example.invalid")):
            subprocess.run(["git", *a], cwd=self.d, capture_output=True, check=True)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def sciezka_bash(self):
        p = Path(self.d).resolve().as_posix()
        return f"/{p[0].lower()}{p[2:]}" if os.name == "nt" and p[1] == ":" else p

    def test_katalog_msys_na_windows(self):
        self.assertEqual(G.msys_na_windows("/d/Projekty/repo"), "D:/Projekty/repo")
        self.assertEqual(G.msys_na_windows("/c"), "C:/")
        self.assertEqual(G.msys_na_windows("/tmp/x"), "/tmp/x")
        self.assertEqual(G.msys_na_windows("repo"), "repo")
        if os.name == "nt":
            self.assertTrue(G.katalog("C:\\x", "/d/Projekty/repo").replace("\\", "/").startswith("D:/Projekty/repo"))
        self.assertIsNone(G.katalog("C:\\x", "$S"))
        self.assertIsNone(G.katalog("C:\\x", "-"))
        self.assertIsNone(G.katalog(None, "repo"))

    def test_cd_na_repo_sprawdza_commit(self):
        Path(self.d, "a.js").write_text("k = '" + FAKE["stripe"] + "'\n", encoding="utf-8")
        subprocess.run(["git", "add", "a.js"], cwd=self.d, check=True)
        powod = G.decyzja(f"cd {self.sciezka_bash()}; git switch -q main && git commit -m x", str(ROOT))
        self.assertIn("a.js", powod)

    def test_cd_i_push_bez_bledu(self):
        Path(self.d, "a.js").write_text("ok\n", encoding="utf-8")
        subprocess.run(["git", "add", "a.js"], cwd=self.d, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "ok"], cwd=self.d, check=True)
        self.assertIsNone(G.decyzja(f"cd {self.sciezka_bash()}; git merge --ff-only x && git push origin HEAD", str(ROOT)))

    def test_blad_sprawdzania_blokuje(self):
        for cmd in ("cd /nie/ma/takiego/katalogu && git push origin main", "cd $S && git commit -m x",
                    "git push origin galaz-ktorej-nie-ma"):
            with self.subTest(cmd=cmd):
                with self.assertRaises(G.BladSprawdzania):
                    G.decyzja(cmd, self.d)

    def test_blad_sprawdzania_kod_2(self):
        payload = json.dumps({"tool_input": {"command": "cd $S && git push origin main"}, "cwd": self.d})
        r = subprocess.run([sys.executable, str(HOOKS / "straz_git.py")], input=payload.encode(), capture_output=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("nie udało się sprawdzić", r.stderr.decode("utf-8"))

    def test_przekierowania_nie_sa_galeziami(self):
        self.assertEqual(G.tokens("git push origin main 2>&1"), ["git", "push", "origin", "main"])
        self.assertEqual(G.tokens("git log > out.txt"), ["git", "log"])
        self.assertEqual(G.tokens("git log >out.txt 2>/dev/null"), ["git", "log"])
        self.assertEqual(G.tokens("git commit -F - < msg.txt"), ["git", "commit", "-F", "-"])
        Path(self.d, "a.js").write_text("ok\n", encoding="utf-8")
        subprocess.run(["git", "add", "a.js"], cwd=self.d, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "ok"], cwd=self.d, check=True)
        self.assertIsNone(G.decyzja("git push origin HEAD 2>&1 | tail -1", self.d))

    def test_push_po_merge_sprawdza_scalana_galaz(self):
        run = lambda *a: subprocess.run(["git", *a], cwd=self.d, capture_output=True, check=True)
        Path(self.d, "a.js").write_text("ok\n", encoding="utf-8")
        run("add", "a.js"); run("commit", "-q", "-m", "ok"); run("branch", "-M", "main")
        run("switch", "-q", "-c", "robocza")
        Path(self.d, "b.js").write_text("x = '" + FAKE["aws"] + "'\n", encoding="utf-8")
        run("add", "b.js"); run("commit", "-q", "-m", "zly"); run("switch", "-q", "main")
        # w chwili hooka main nie ma jeszcze commita z sekretem – sprawdzana jest też gałąź „robocza”
        self.assertIn("b.js", G.decyzja("git merge --ff-only robocza && git push origin main", self.d))

    def test_cd_bez_git_commit_nie_blokuje(self):
        self.assertIsNone(G.decyzja("cd $S && git status && node --test", self.d))


class PlikiKrytyczneTest(unittest.TestCase):
    def ask(self, path, tool="Edit"):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return P.decyzja({"tool_name": tool, "tool_input": {key: path}}, str(ROOT))

    def test_pyta(self):
        for p in ("supabase/schema.sql", "supabase/functions/x/test.sql", "privacy.html",
                  ".well-known/assetlinks.json", ".github/workflows/update-data.yml", "CNAME",
                  "manifest.webmanifest", "billing.js", "src/payment/x.ts", "platnosci.js",
                  str(ROOT / "privacy.html")):
            with self.subTest(p=p):
                out = self.ask(p)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")
                self.assertIn("właściciel", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_notebook(self):
        self.assertIsNotNone(self.ask("supabase/x.sql", "NotebookEdit"))

    def test_bez_pytania(self):
        for p in ("app.js", "index.html", "supabase/functions/powiadomienia/index.ts", "tests/test_hooki.py",
                  "CLAUDE.md", os.path.join(tempfile.gettempdir(), "privacy.html"), ""):
            with self.subTest(p=p):
                self.assertIsNone(self.ask(p))


class RecenzentBashTest(unittest.TestCase):
    def test_dozwolone(self):
        for c in ("git diff main...HEAD", "git log --oneline -5", "git show HEAD --stat", "git status",
                  "node --test tests/*.test.js", "TZ=UTC node --test tests/time.test.js",
                  'python -m unittest discover -s tests -p "test_*.py"', "cd repo && git diff | head -50"):
            with self.subTest(c=c):
                self.assertTrue(R.dozwolone(c))

    def test_zabronione(self):
        for c in ("git commit -m x", "git push", "rm -rf x", "git diff > plik.txt", "git diff --output=x",
                  "echo $(git log)", "python skrypt.py", "git checkout main", "node app.js", ""):
            with self.subTest(c=c):
                self.assertFalse(R.dozwolone(c))


class SettingsTest(unittest.TestCase):
    def test_hooki_zarejestrowane(self):
        s = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        cmds = {h["matcher"]: h["hooks"][0]["command"] for h in s["hooks"]["PreToolUse"]}
        self.assertIn("straz_git.py", cmds["Bash|PowerShell"])
        self.assertIn("pliki_krytyczne.py", cmds["Edit|Write|MultiEdit|NotebookEdit"])
        self.assertIn("recenzent_bash.py", (ROOT / ".claude" / "agents" / "recenzent.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
