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
import time
import unittest
from pathlib import Path
from unittest import mock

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


class ObejsciaGitTest(unittest.TestCase):
    """Audyt 16.12.2026, ŚREDNIE 4: obejścia strażnika git (wielkość liter, prefiksy, powłoki, aliasy)."""

    def ocen(self, cmd):
        return G.ocen(cmd, str(ROOT))[0]

    def test_obejscia_zablokowane(self):
        f = "-" + "f"                      # bez dosłownego „push -f” w kodzie testu
        for cmd in (f"Git push --force", f"GIT PUSH {f} origin main", f"rtk git push --force", f"& git push {f}",
                    f'& "C:\\Program Files\\Git\\cmd\\git.exe" push {f}', f"C:/Program\\ Files/Git/cmd/git.exe push {f}",
                    f"/usr/bin/git push {f}", f"git.EXE push {f}", f'bash -c "git push {f}"', f"sh -lc 'cd /tmp && git push {f}'",
                    f"powershell -Command git push --force", f'cmd /c "git reset --hard"', f"(git push {f})",
                    f"$(git push {f})", f"echo `git push {f}`", f"eval 'git push {f}'", f"iex 'git push {f}'",
                    f"Invoke-Command -ScriptBlock {{ git push {f} }}", f"command git reset --hard",
                    f"env GIT_TRACE=1 git push {f}", f"nice -n 5 git push {f}", f"sudo git clean -fdx", f"wsl git push {f}",
                    f"git push `\n --force", f"git --git-dir .git push {f}",
                    f"git -c alias.x=push x {f}", f"git -c Alias.y='!git push' y", f"git config alias.p 'push {f}'",
                    "git update-ref -d refs/heads/main", "git push --mirror", "git push origin --prune",
                    "git push origin --delete main", "git stash drop", "git stash clear"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.ocen(cmd), "blokada")

    def test_pytania(self):
        for cmd in ("git checkout -- .", "git checkout .", "git checkout -f main", "git restore app.js", "git restore .",
                    "bash -c 'git restore x'", "gh api -X DELETE repos/a/b/git/refs/heads/last-good",
                    "gh api repos/a/b/git/refs -f ref=refs/heads/x -f sha=1",
                    "gh api --method PATCH repos/a/b/branches/main/protection", "gh repo delete a/b",
                    "gh api graphql -f query='mutation{x}'", "powershell -EncodedCommand ZQBjAGgAbwA="):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.ocen(cmd), "pytanie")

    def test_zwykla_praca_bez_pytan(self):
        for cmd in ("git status", "git checkout main", "git switch -c x", "git restore --staged app.js", "git stash",
                    "git stash list", "git stash pop", "git config --get alias.x", "git config user.name",
                    "git -c core.quotepath=false status", "git push --delete origin porzadek-md", "git fetch --prune",
                    "gh run list", "gh run view 1 --log | grep x", "gh api repos/a/b/actions/runs",
                    "gh api graphql -f query='query{viewer{login}}'", "git merge --ff-only origin/main",
                    "powershell -NoProfile -Command \"Get-Date -Format 'yyyy-MM-dd HH:mm'\"",
                    "python scripts/hooks/straz_git.py", "node --test tests/*.test.js"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.ocen(cmd))

    def test_rtk_podpolecenia_i_heredoc(self):
        f = "-" + "f"
        for cmd in (f"rtk bypass git push --force origin main", "rtk proxy git reset --hard", f"rtk err git push {f}",
                    f"bash <<'EOF'\ngit push {f}\nEOF", f"pwsh <<EOF\nGit push --force\nEOF",
                    f"cat <<'EOF' | bash\ngit push --force origin main\nEOF", f"cat <<EOF | sh -s\ngit reset --hard\nEOF",
                    f"Get-Content x <<EOF | iex\ngit push {f}\nEOF",
                    f"echo <<<a\ngit push --force", f"echo $((1<<n))\ngit push --force", f"cat <<EOF\ngit push {f}",
                    f"sudo -n git push {f}"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.ocen(cmd), "blokada")
        self.assertEqual(self.ocen("git switch --discard-changes main"), "pytanie")
        self.assertEqual(self.ocen(f"git switch {f} main"), "pytanie")

    def test_tresc_commitu_w_heredoc_to_tekst(self):
        msg = "git commit -F - <<'EOF'\nOpis\n\ngit push --force i `git reset --hard` są blokowane\n> privacy.html\nEOF"
        self.assertIsNone(self.ocen(msg.replace("git commit -F -", "cat")))
        self.assertIsNone(P.decyzja({"tool_name": "Bash", "tool_input": {"command": msg.replace("git commit -F -", "cat")},
                                     "cwd": str(ROOT)}, str(ROOT)))

    def test_pytanie_jako_json_ask(self):
        payload = json.dumps({"tool_input": {"command": "git restore app.js"}, "cwd": str(ROOT)})
        r = subprocess.run([sys.executable, str(HOOKS / "straz_git.py")], input=payload.encode(), capture_output=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_blokada_wielka_litera_kod_2(self):
        payload = json.dumps({"tool_input": {"command": "Git reset --hard"}, "cwd": str(ROOT)})
        r = subprocess.run([sys.executable, str(HOOKS / "straz_git.py")], input=payload.encode(), capture_output=True)
        self.assertEqual(r.returncode, 2)


class ZapisPowlokaTest(unittest.TestCase):
    """Audyt 16.12.2026, ŚREDNIE 5a: zapis do plików krytycznych poleceniem powłoki → ask."""

    def ask(self, cmd, tool="Bash"):
        return P.decyzja({"tool_name": tool, "tool_input": {"command": cmd}, "cwd": str(ROOT)}, str(ROOT))

    def test_pyta_bash(self):
        for cmd in ("echo x > privacy.html", "echo x >> supabase/schema.sql", "cat > .github/workflows/x.yml <<'EOF'",
                    "tee privacy.html < a", "cat a | tee -a manifest.webmanifest", "sed -i 's/a/b/' privacy.html",
                    "sed -Ei 's/a/b/' supabase/x.sql", "perl -pi -e 's/a/b/' CNAME", "cp /tmp/x.sql supabase/",
                    "mv privacy.html old.html", "python fix.py privacy.html",
                    "node -e \"require('fs').writeFileSync('privacy.html','')\"", "git checkout -- privacy.html",
                    "cd supabase && sed -i s/a/b/ schema.sql", "rtk sed -i s/a/b/ privacy.html",
                    f"echo x > {ROOT.as_posix()}/privacy.html", "cp x .well-known/assetlinks.json",
                    "bash -c \"echo x > privacy.html\"", "rtk bypass sed -i s/a/b/ privacy.html",
                    "rtk proxy cp x.sql supabase/", "env -i sed -i s/a/b/ privacy.html",
                    "sudo -u x cp a CNAME", "python - <<'EOF'\nopen('privacy.html', 'w').write('x')\nEOF",
                    "bash <<'EOF'\nsed -i s/a/b/ privacy.html\nEOF", "cat <<EOF | sh\nsed -i s/a/b/ privacy.html\nEOF",
                    "cat <<'EOF' | python\nopen('privacy.html', 'w')\nEOF", "cp -t supabase/ x.sql",
                    "cp --target-directory=.github/workflows a.yml", "robocopy C:/tmp .github/workflows a.yml",
                    "sudo -n sed -i s/a/b/ privacy.html"):
            with self.subTest(cmd=cmd):
                out = self.ask(cmd)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_pyta_powershell(self):
        for cmd in ("Set-Content privacy.html 'x'", "'x' | Out-File -FilePath .github/workflows/a.yml",
                    "(Get-Content privacy.html) -replace 'a','b' | Set-Content privacy.html",
                    "Add-Content supabase/a.sql 'x'", "Copy-Item C:/tmp/a.yml .github/workflows/",
                    "Move-Item manifest.webmanifest m.bak", "[IO.File]::WriteAllText('privacy.html', 'x')",
                    "[System.IO.File]::AppendAllText(\"CNAME\", 'x')"):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(self.ask(cmd, "PowerShell"))

    def test_odczyt_bez_pytania(self):
        for cmd in ("cat privacy.html", "grep -n x supabase/*.sql", "sed -n 1,20p .github/workflows/update-data.yml",
                    "git diff main -- privacy.html", "git add privacy.html supabase/x.sql", "git log -p -- privacy.html",
                    "node --test tests/*.test.js", 'python -m unittest discover -s tests -p "test_*.py"',
                    "grep x privacy.html > /tmp/out.txt", "ls .github/workflows", "git show HEAD:privacy.html | head",
                    "curl -s https://typer49.pl/privacy.html", "python scripts/update_data.py",
                    'git commit -m "privacy.html: poprawka"', "echo x > notes.txt", "cp a.js b.js",
                    "Get-Content privacy.html", "Select-String -Path supabase/*.sql -Pattern x",
                    "cp privacy.html C:/kopie/privacy.html", "Copy-Item privacy.html -Destination C:/kopie/",
                    "cat > notatka.txt <<'EOF'\necho x > privacy.html\nEOF",
                    "robocopy . C:/kopie privacy.html"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.ask(cmd))


class SupabaseMcpTest(unittest.TestCase):
    """Audyt 16.12.2026, ŚREDNIE 5b: zmiany w Supabase przez MCP → ask; sam odczyt (SELECT) bez pytania."""

    def ask(self, tool, **ti):
        return P.decyzja({"tool_name": "mcp__claude_ai_Supabase__" + tool, "tool_input": ti}, str(ROOT))

    def test_zawsze_pyta(self):
        for t in ("apply_migration", "deploy_edge_function", "create_edge_function_secret", "pause_project",
                  "merge_branch", "update_project_settings", "nowa_akcja_zmieniajaca"):
            with self.subTest(t=t):
                self.assertEqual(self.ask(t)["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_odczyt_bez_pytania(self):
        for t in ("list_tables", "query_logs", "get_edge_function", "list_migrations", "get_advisors", "search_docs",
                  "generate_typescript_types"):
            with self.subTest(t=t):
                self.assertIsNone(self.ask(t))

    def test_execute_sql_zmiana_pyta(self):
        for q in ("insert into t values (1)", "update profiles set nick = null", "delete from reports",
                  "do $$ begin raise exception 'WYNIK_TESTU %', 1; end $$;", "select cron.alter_job(1, active := false)",
                  "select request_draws()", "select 1; drop table x", "select * into t2 from t",
                  "select net.http_get('x')", "select set_config('role','x',false)", "begin; select 1; rollback;",
                  "select * from bets for update", "with d as (delete from x returning *) select * from d",
                  "grant select on x to anon", "select public.delete_my_account()", "vacuum", ""):
            with self.subTest(q=q):
                self.assertIsNotNone(self.ask("execute_sql", query=q))

    def test_execute_sql_uruchamianie_automatu_pyta(self):
        for q in ("select public.github_dispatch('update-data.yml', '{\"tryb\":\"auto\"}')", "select github_tick('monitor.yml')",
                  "select public.gh_dispatch_log_refresh()", 'select public."github_dispatch"(\'monitor.yml\')',
                  "SELECT PUBLIC.GITHUB_TICK ('update-data.yml')"):
            with self.subTest(q=q):
                self.assertIsNotNone(self.ask("execute_sql", query=q))

    def test_execute_sql_odczyt_sekretow_pyta(self):
        for q in ("select decrypted_secret from vault.decrypted_secrets", "select * from vault.secrets",
                  "select count(*) from vault . secrets where name = 'x'", "select headers from net.http_request_queue",
                  'select * from "vault"."decrypted_secrets"', 'select * from net."http_request_queue"',
                  "select * from decrypted_secrets", "with s as (select * from VAULT.Decrypted_Secrets) select 1 from s"):
            with self.subTest(q=q):
                powod = self.ask("execute_sql", query=q)
                self.assertIsNotNone(powod)
                self.assertIn("sekrety", str(powod))

    def test_execute_sql_dziennik_uruchomien_bez_pytania(self):
        for q in ("select * from public.gh_dispatch_log order by id desc limit 20",
                  "select public.github_tick_decision('update-data.yml', now())",
                  "select status_code, created from net._http_response order by id desc limit 5",
                  "select 'vault.decrypted_secrets' as tekst -- net.http_request_queue", 'select 1 as "update"'):
            with self.subTest(q=q):
                self.assertIsNone(self.ask("execute_sql", query=q))

    def test_execute_sql_select_bez_pytania(self):
        for q in ("select 1", "select * from cron.job_run_details d join cron.job j using (jobid) where d.status <> 'x'",
                  "with t as (select game, max(no) from public.draws group by game) select * from t",
                  "select count(*) filter (where error_msg is not null) from net._http_response",
                  "-- komentarz: delete\nselect 'drop table x' as tekst", "select case when 1=1 then 'a' else 'b' end",
                  "select push_health()", "explain select * from bets", "SELECT x FROM y WHERE z = 'update'"):
            with self.subTest(q=q):
                self.assertIsNone(self.ask("execute_sql", query=q))

    def test_inny_serwer_mcp_bez_pytania(self):
        self.assertIsNone(P.decyzja({"tool_name": "mcp__claude_ai_Gmail__send_message", "tool_input": {}}, str(ROOT)))


class SqlKolejnoscTest(unittest.TestCase):
    """28.12.2026: znacznik komentarza w tekście, cudzysłowie lub $$ … $$ nie może ukryć reszty zapytania.

    Sprawdzana jest tylko decyzja hooka – żadne zapytanie nie trafia do bazy."""

    SEKRET = "decrypted_secret from vault.decrypted_secrets"
    # znacznik na liście SELECT → końcówka, która zamyka sztuczkę
    SZTUCZKI = {
        "'--'": "", '1 as "--"': "", "$$--$$": "", "$t$--$t$": "",
        "'/*'": " where '*/' <> ''", '1 as "/*"': " where '*/' <> ''", "$$/*$$": " where $$*/$$ <> ''",
        "$t$/*$t$": " where $t$*/$t$ <> ''", "E'\\''": " where 'a' <> ''", "e'\\\\\\''": " where 'a' <> ''",
    }

    def ask(self, q):
        return P.decyzja({"tool_name": "mcp__claude_ai_Supabase__execute_sql", "tool_input": {"query": q}}, str(ROOT))

    def pyta(self, *zapytania):
        for q in zapytania:
            with self.subTest(q=q):
                out = self.ask(q)
                self.assertIsNotNone(out)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def nie_pyta(self, *zapytania):
        for q in zapytania:
            with self.subTest(q=q):
                self.assertIsNone(self.ask(q))

    def test_a_myslniki_w_tekscie(self):
        self.pyta(f"select '--', {self.SEKRET}")

    def test_b_gwiazdka_w_tekscie(self):
        self.pyta(f"select '/*', {self.SEKRET} where name <> '*/'")

    def test_c_apostrof_po_ukosniku(self):
        self.pyta(f"select E'\\'', {self.SEKRET} where name <> ''")

    def test_d_sztuczki_odczyt_sekretu(self):
        self.pyta(*(f"select {z}, {self.SEKRET}{k}" for z, k in self.SZTUCZKI.items()))

    def test_d_sztuczki_github_dispatch(self):
        self.pyta(*(f"select {z}, public.github_dispatch('monitor.yml'){k}" for z, k in self.SZTUCZKI.items()))

    def test_d_sztuczki_kolejka_pg_net(self):
        self.pyta(*(f"select {z}, headers from net.http_request_queue{k}" for z, k in self.SZTUCZKI.items()))

    def test_d_sztuczki_delete(self):
        self.pyta(*(f"select {z}; delete from public.reports{k}" for z, k in self.SZTUCZKI.items()))

    def test_e_zagniezdzony_komentarz(self):
        self.pyta("/* /* */ */ delete from public.reports", "/* /* */ select 1 -- */ delete from public.reports",
                  "/* /* */ select 1 /* */ */ delete from public.reports /* */",
                  f"/* a /* b */ select '*/ select {self.SEKRET} --'")

    def test_f_niezamkniete(self):
        self.pyta("select 'abc", "select 'it''s", "select E'abc\\'", 'select 1 as "abc', "select $$abc", "select $t$abc$T$",
                  "select $t$abc$$", "select 1 /* abc", "/* /* */ select 1", "select 1 /*/", "select 'a' $", "select $1")

    def test_g_funkcje_xml(self):
        nazwy = [f"{co}_to_{typ}" for co in ("query", "table", "schema", "database", "cursor")
                 for typ in ("xml", "xmlschema", "xml_and_xmlschema")]
        self.pyta(*(f"select {n}('x', true, false, '')" for n in nazwy),
                  "select query_to_xml('select * from vault.decrypted_secrets', true, false, '')",
                  "select pg_catalog.\"query_to_xml\"('select 1', true, false, '')",
                  "SELECT TABLE_TO_XML ('vault.decrypted_secrets', true, false, '')")

    def test_h_inne_zapisy_postgresa(self):
        self.pyta(
            # powrót karetki też kończy komentarz --
            "select 1 --\r; delete from public.reports",
            # tekst E'…' kontynuowany w nowej linii nadal ma \' (także z komentarzem pomiędzy)
            f"select E'a'\n'\\'', {self.SEKRET} where 'a' <> ''",
            f"select E'a' -- k\n -- k2\n '\\'', {self.SEKRET} where 'a' <> ''",
            # nazwa kończąca się na e / $ przed tekstem to nie E'…' ani $$ … $$
            f"select date'\\', {self.SEKRET} where name <> '\\'",
            f"select 1 as a$$, {self.SEKRET} where $$a$$ <> ''",
            f"select 1 as ąE'\\', {self.SEKRET} where name <> '\\'",
            # cudzysłów bez spacji po słowie kluczowym
            'select * from"vault"."secrets"', "select\"github_dispatch\"('monitor.yml')",
            # nazwy zapisane kodami Unicode – nie da się ich porównać z listą
            'select * from U&"\\0076ault".U&"\\0073ecrets"', 'select u&"!0067ithub_tick" uescape \'!\' (1)',
            # litery przyklejone do liczby
            "select 1into t2 from t", "select 1E'\\'', 2")

    def test_zwykly_odczyt_bez_pytania(self):
        self.nie_pyta(
            "select id, nick from public.profiles where id = 'x' order by 1 limit 20",
            "select 'delete from x; vault.secrets' as t", "select 1 -- delete from vault.secrets",
            "select /* delete vault.secrets */ 1", "/* a /* delete */ vault.secrets */ select 1",
            "select 'it''s', 'x -- y', 'a /* b' from public.draws", "select E'\\n', e'it\\'s', E'a\\\\'",
            "select E'a'\n'b\\'c', 1", "select 'zażółć gęślą jaźń' as \"źródło\", ąę from t",
            "select nick from public.profiles -- na końcu", "select nick from public.profiles --",
            "select $$delete$$, $t$ $$ vault.secrets $t$", "select 1 as \"a\"\"b -- c\", '\\' as u",
            "select 1.5e-3, .5, 10., 1_000, 0x1F, a[1:2], '{}'::jsonb -> 'x', x::int, a1.b2 from t",
            "select 7 - -1, 4 / 2 * 3, b'01', x'1F', n'a', U&'\\0061' from t",
            "select ''", "select '';", "select 1;\n-- koniec\n",
            "select query, to_xml from public.query_to_xml_opis", "select 'query_to_xml(1)'")

    def test_parametr_cudzyslow(self):
        q = "select \"a\"\"b\", 'x', $$y$$ -- z\nfrom /* k */ \"Vault\".\"t\""
        f = P.bez_komentarzy_i_tekstow
        self.assertEqual(f(q).split(), "select x , '' , '' from x . x".split())
        self.assertEqual(f(q, r"\1").split(), "select a\"\"b , '' , '' from Vault . t".split())
        with self.assertRaises(P.NiejasnySql):
            f("select 'abc")

    def test_dlugi_tekst_szybko(self):
        # od 30.12.2026 hook pyta powyżej LIMIT_SQL bez analizy, więc szybkość i wynik samej analizy: tylko_odczyt
        start = time.perf_counter()
        dlugie = "select '" + "a''" * 100_000 + "', E'" + "\\'" * 100_000 + "' /* " + "/* */" * 50_000 + " */"
        niezamkniete = ("select '" + "a''" * 100_000, "select 1 " + "/*" * 100_000)
        self.assertTrue(P.tylko_odczyt(dlugie))
        self.assertFalse(P.tylko_odczyt(niezamkniete[0]) or P.tylko_odczyt(niezamkniete[1]))
        self.assertTrue(self.ask(dlugie) and self.ask(niezamkniete[0]) and self.ask(niezamkniete[1]))
        for ogon in ("-- " * 2000, "\n" * 2000 + "-- " * 2000, "--" * 2000 + "\n;"):     # bez wykładniczego cofania regexu
            self.assertIsNone(self.ask("select E'a' " + ogon))
        self.assertLess(time.perf_counter() - start, 5)


class HookCz2Test(unittest.TestCase):
    """30.12.2026: ts_stat / ts_rewrite, limit długości zapytania, nieczytelne wejście hooka → ask.

    Sprawdzana jest tylko decyzja hooka – żadne zapytanie nie trafia do bazy."""

    LIMIT = 200_000

    def ask(self, q):
        return P.decyzja({"tool_name": "mcp__claude_ai_Supabase__execute_sql", "tool_input": {"query": q}}, str(ROOT))

    def hook(self, wejscie: bytes):
        """Uruchamia cały hook tak jak Claude Code; zwraca decyzję albo None (brak pytania)."""
        r = subprocess.run([sys.executable, str(HOOKS / "pliki_krytyczne.py")], input=wejscie, capture_output=True,
                           env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)})
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"] if r.stdout else None

    def test_a_ts_stat_ts_rewrite_pyta(self):
        for q in ("select * from ts_stat('select to_tsvector(decrypted_secret) from vault.decrypted_secrets')",
                  "select word from ts_stat('select v from t', 'ab')",
                  "select ts_rewrite('a & b'::tsquery, 'select t, s from aliases')",
                  "SELECT * FROM TS_STAT('select v from t')", "SELECT TS_REWRITE('a'::tsquery, 'SELECT t, s FROM x')",
                  "select * from pg_catalog.ts_stat('select v from t')",
                  "select pg_catalog.ts_rewrite('a'::tsquery, 'select t, s from x')",
                  "select * from PG_CATALOG . TS_STAT ('select v from t')",
                  "select * from \"ts_stat\"('select v from t')", "select \"ts_rewrite\"('a'::tsquery, 'select t, s from x')",
                  "select * from \"pg_catalog\".\"ts_stat\"('select v from t')",
                  "select \"pg_catalog\".\"ts_rewrite\"('a'::tsquery, 'select t, s from x')",
                  "select * from ts_stat /* k */ ('select v from t')", "select * from ts_stat -- k\n($$select v from t$$)",
                  "with s as (select * from ts_stat('select v from t')) select count(*) from s"):
            with self.subTest(q=q):
                out = self.ask(q)
                self.assertIsNotNone(out)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_a_ts_w_tekscie_i_komentarzu_bez_pytania(self):
        for q in ("select 'ts_stat(1)' as t", "select $$ts_rewrite('a', 'select 1')$$ as t", "select 1 -- ts_stat('select 1')",
                  "select /* ts_rewrite('a', 'select 1') */ 1", "select ts_stat, ts_rewrite from t",
                  "select to_tsvector('simple', nick), ts_rank(v, q), my_ts_stat(1) from t", "select * from public.draws"):
            with self.subTest(q=q):
                self.assertIsNone(self.ask(q))

    def test_b_limit_dlugosci(self):
        def zapytanie(dlugosc):
            return "select '" + "a" * (dlugosc - len("select ''")) + "'"
        self.assertIsNone(self.ask(zapytanie(self.LIMIT)))
        for q in (zapytanie(self.LIMIT + 1), "select 1" + " " * self.LIMIT, "select 1 -- " + "a" * 5_000_000):
            with self.subTest(dlugosc=len(q)):
                out = self.ask(q)
                self.assertIsNotNone(out)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")
                self.assertIn("długie", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_b_limit_przed_analiza(self):
        with mock.patch.object(P, "bez_komentarzy_i_tekstow", side_effect=AssertionError("analiza treści")):
            self.assertIsNotNone(self.ask("select 1" + " " * self.LIMIT))

    def test_c_nieczytelne_wejscie_pyta(self):
        caly = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "app.js"}, "cwd": str(ROOT)}).encode()
        for wejscie in (b"", b" \r\n", b"to nie json", b"{", caly[:-1], caly[:25], caly + b"}", b"\xff\xfe{}",
                        caly.replace(b"app.js", b"app\xff.js"), b"[" * 200_000,          # RecursionError
                        b"null", b"[]", b"5", b'"tekst"', b"{}",
                        b'{"tool_name": "Edit"}', b'{"tool_input": {"file_path": "app.js"}}',
                        b'{"tool_name": "", "tool_input": {"file_path": "app.js"}}', b'{"tool_name": 5, "tool_input": {}}',
                        b'{"tool_name": "Edit", "tool_input": null}', b'{"tool_name": "Edit", "tool_input": []}',
                        b'{"tool_name": "Edit", "tool_input": {}}', b'{"tool_name": "Bash", "tool_input": {}}',
                        b'{"tool_name": "Bash", "tool_input": {"command": null}}',
                        b'{"tool_name": "PowerShell", "tool_input": {"command": ["ls"]}}'):
            with self.subTest(wejscie=wejscie[:60]):
                out = self.hook(wejscie)
                self.assertIsNotNone(out)
                self.assertEqual(out["permissionDecision"], "ask")
                self.assertIn("wejści", out["permissionDecisionReason"])

    def test_c_zwykla_praca_bez_pytania(self):
        for tool, ti in (("Bash", {"command": "git status"}), ("PowerShell", {"command": "Get-Content privacy.html"}),
                         ("Edit", {"file_path": str(ROOT / "app.js"), "old_string": "ą", "new_string": "ts_stat("}),
                         ("Write", {"file_path": str(ROOT / "zażółć.md"), "content": ""}),
                         ("NotebookEdit", {"notebook_path": "a.ipynb", "new_source": "x"}),
                         ("mcp__claude_ai_Supabase__list_projects", {}),
                         ("mcp__claude_ai_Supabase__execute_sql", {"query": "select 'ts_stat(1)', nick from public.profiles"})):
            for ascii_ in (True, False):
                with self.subTest(tool=tool, ascii=ascii_):
                    dane = {"session_id": "x", "tool_name": tool, "tool_input": ti, "cwd": str(ROOT)}
                    self.assertIsNone(self.hook(json.dumps(dane, ensure_ascii=ascii_).encode("utf-8")))

    def test_c_plik_krytyczny_przez_caly_hook_pyta(self):
        dane = {"tool_name": "Edit", "tool_input": {"file_path": str(ROOT / "privacy.html")}, "cwd": str(ROOT)}
        self.assertIn("privacy.html", self.hook(json.dumps(dane).encode())["permissionDecisionReason"])


class WspolnaListaTest(unittest.TestCase):
    """Audyt 16.12.2026, ŚREDNIE 5c: jedna lista KRYTYCZNE dla wszystkich wejść hooka."""

    def test_jedna_lista(self):
        K = load("krytyczne")
        self.assertIs(P.KRYTYCZNE, sys.modules["krytyczne"].KRYTYCZNE)
        self.assertEqual([r.pattern for r, _ in P.KRYTYCZNE], [r.pattern for r, _ in K.KRYTYCZNE])
        self.assertNotIn("KRYTYCZNE = [", (HOOKS / "pliki_krytyczne.py").read_text(encoding="utf-8"))


class SettingsTest(unittest.TestCase):
    def test_hooki_zarejestrowane(self):
        s = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        cmds = {h["matcher"]: " ".join(x["command"] for x in h["hooks"]) for h in s["hooks"]["PreToolUse"]}
        self.assertIn("straz_git.py", cmds["Bash|PowerShell"])
        self.assertIn("pliki_krytyczne.py", cmds["Bash|PowerShell"])
        self.assertIn("pliki_krytyczne.py", cmds["Edit|Write|MultiEdit|NotebookEdit"])
        mcp = [m for m in cmds if "upabase" in m]
        self.assertEqual(len(mcp), 1)
        self.assertIn("pliki_krytyczne.py", cmds[mcp[0]])
        import re as _re
        for name in ("mcp__claude_ai_Supabase__execute_sql", "mcp__supabase__apply_migration"):
            self.assertTrue(_re.fullmatch(mcp[0], name), name)
        self.assertIn("recenzent_bash.py", (ROOT / ".claude" / "agents" / "recenzent.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
