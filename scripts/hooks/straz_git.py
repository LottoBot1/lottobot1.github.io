#!/usr/bin/env python3
"""Hook Claude Code (PreToolUse, Bash/PowerShell): strażnik poleceń git w Typer49.

Czyta z stdin JSON hooka ({"tool_name", "tool_input": {"command"}, "cwd", ...}).
- Zawsze blokuje: git push z --force / -f / --force-with-lease / +refspec / --mirror / --prune, push do
  last-good i usuwanie main, git reset --hard, git clean -f, git branch -D, git update-ref -d,
  git stash drop/clear, aliasy z wiersza poleceń (git -c alias.…) i ustawianie aliasów (git config alias.…).
- Pyta właściciela („ask”): git checkout -- / git checkout . / git checkout -f, git restore (poza samym
  --staged), gh api z metodą inną niż GET (zmiany refów, gałęzi, reguł), gh repo delete/rename/archive,
  powershell -EncodedCommand (treści nie da się sprawdzić).
- Rozpoznaje git bez względu na wielkość liter (PowerShell), z pełną ścieżką do git.exe, po prefiksach
  (rtk, &, command, env, sudo, VAR=…, nawiasy, $(…)) i wewnątrz bash -c / sh -c / powershell -c /
  pwsh -Command / cmd /c / eval / iex.
- Przy „git commit” sprawdza zmiany w stage (a gdy w tym samym poleceniu jest „git add” albo
  „commit -a” – też zmiany w plikach i nowe pliki), przy „git push” – commity, których nie ma na
  zdalnym repozytorium. Szuka sekretów i plików z kluczami; blokuje z krótkim komunikatem (plik + rodzaj),
  nigdy nie wypisuje samego sekretu.
Blokada = kod wyjścia 2 + powód na stderr (Claude Code przerywa polecenie i pokazuje powód).
Tylko biblioteka standardowa. Wyjątek dla fałszywego alarmu: dopisz wzorzec do DOZWOLONE poniżej.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from krytyczne import RTK_PODPOLECENIA, heredoc  # noqa: E402  (wspólne z pliki_krytyczne.py)

# Wzorce sekretów: (rodzaj, regex). Regexy są zapisane tak, by nie pasowały same do siebie.
SEKRETY = [
    ("klucz Stripe (sk_/rk_)", re.compile(r"\b[sr]k_(?:live|test)_[0-9A-Za-z]{6,}")),
    ("klucz prywatny (BEGIN … PRIVATE KEY)", re.compile(r"-{5}BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-{5}")),
    ("token GitHub (ghp_)", re.compile(r"\bghp_[0-9A-Za-z]{20,}")),
    ("token GitHub (github_pat_)", re.compile(r"\bgithub_pat_[0-9A-Za-z_]{20,}")),
    ("klucz AWS (AKIA…)", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("klucz tajny Supabase (sb_secret_)", re.compile(r"\bsb_secret_[0-9A-Za-z_-]{10,}")),
    ("klucz prywatny JWK (pole \"d\")", re.compile(r"\"d\"\s*:\s*\"[0-9A-Za-z_-]{40,}\"")),
]
JWT = re.compile(r"\beyJ[0-9A-Za-z_-]{5,}\.(eyJ[0-9A-Za-z_-]{5,})\.[0-9A-Za-z_-]{10,}")
# Pliki, których nigdy nie commitujemy (nazwa pliku, bez katalogu).
PLIKI = [
    ("plik keystore (.jks)", re.compile(r"\.jks$", re.I)),
    ("plik keystore (.keystore)", re.compile(r"\.keystore$", re.I)),
    ("plik .env", re.compile(r"^\.env", re.I)),
]
# LISTA DOZWOLONA: dopasowanie, które zawiera któryś z tych wzorców, nie jest blokowane.
# Klucz anon/publishable Supabase (config.js), publiczny klucz VAPID i odciski SHA-256
# (assetlinks.json, monitor.py) nie pasują do żadnego wzorca – nie trzeba ich tu wpisywać.
# JWT z rolą inną niż service_role (np. anon) jest przepuszczany zawsze.
DOZWOLONE: list[re.Pattern] = []

SEP = re.compile(r"&&|\|\||(?<![>&\d])&(?![>&\d])|[;|\n`]|\$\(")
# pełna ścieżka do git(.exe): "C:\Program Files\Git\cmd\git.exe", C:/.../git.exe, /usr/bin/git → git
GIT_SCIEZKA = [
    re.compile(r"""(["'])[^"'\n]*[\\/]git(?:\.exe)?\1""", re.I),
    re.compile(r"""(?<![\w./\\-])(?:\\\s|[^\s"'|;&<>()])*[\\/]git(?:\.exe)?(?=[\s)]|$)""", re.I),
]
# prefiksy przed właściwym poleceniem (rtk git …, & git …, command git …, env A=1 git …)
PREFIKSY = {"rtk", "&", ".", "command", "builtin", "env", "sudo", "exec", "nohup", "time", "nice", "xargs",
            "call", "start", "invoke-command", "icm", "wsl"}
POWLOKI_C = {"bash", "sh", "zsh", "dash", "ksh", "git-bash"}
POWLOKI_PS = {"powershell", "pwsh"}
OPCJE_Z_WARTOSCIA = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env",
                     "--exec-path"}


def jwt_role(segment: str) -> str | None:
    try:
        pad = "=" * (-len(segment) % 4)
        return json.loads(base64.urlsafe_b64decode(segment + pad)).get("role")
    except (ValueError, binascii.Error, AttributeError):
        return None


def dozwolone(text: str) -> bool:
    return any(p.search(text) for p in DOZWOLONE)


def znajdz_sekret(line: str) -> str | None:
    """Rodzaj sekretu w linii albo None."""
    for kind, rx in SEKRETY:
        m = rx.search(line)
        if m and not dozwolone(m.group(0)):
            return kind
    for m in JWT.finditer(line):
        if jwt_role(m.group(1)) == "service_role" and not dozwolone(m.group(0)):
            return "klucz service_role Supabase (JWT)"
    return None


def zly_plik(path: str) -> str | None:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    for kind, rx in PLIKI:
        if rx.search(name) and not dozwolone(path):
            return kind
    return None


def skanuj_diff(diff: str) -> list[tuple[str, str]]:
    """Dodane linie z diffu (format git) → [(plik, rodzaj)]."""
    found, path = [], "?"
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and not line.startswith("+++"):
            kind = znajdz_sekret(line)
            if kind and (path, kind) not in found:
                found.append((path, kind))
    return found


class BladSprawdzania(Exception):
    """Nie da się sprawdzić commita/pusha – hook blokuje (kod 2), zamiast przepuszczać."""


def git(cwd: str | None, *args: str, wymagane: bool = True) -> str:
    if not cwd or not os.path.isdir(cwd):
        raise BladSprawdzania(f"nie znaleziono katalogu repozytorium ({cwd or 'nieznany'})")
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=8)
    if r.returncode != 0:
        if not wymagane:
            return ""
        raise BladSprawdzania(f"git {args[0]} zakończył się błędem ({r.returncode})")
    return r.stdout.decode("utf-8", "replace")


MSYS = re.compile(r"^/([A-Za-z])(?:/|$)")


def msys_na_windows(arg: str) -> str:
    """Ścieżka Git Bash /c/Users/... → C:/Users/... (inne bez zmian)."""
    m = MSYS.match(arg)
    return f"{m.group(1).upper()}:/" + arg[m.end():] if m else arg


def katalog(cur: str | None, arg: str) -> str | None:
    """Katalog po „cd arg” (Git Bash: /c/... → C:/...); None, gdy nie da się go ustalić (zmienne, „cd -”)."""
    if cur is None or not arg or arg == "-" or "$" in arg or "%" in arg:
        return None
    arg = os.path.expanduser(arg)
    if os.name == "nt":
        arg = msys_na_windows(arg)
    return os.path.normpath(os.path.join(cur, arg))


REDIR = re.compile(r"^(?:\d*|&)(?:>>?|<)(?:&\d+)?(.*)$")


def tokens(segment: str) -> list[str]:
    """Słowa polecenia bez przekierowań (2>&1, >plik, < plik, &>/dev/null)."""
    try:
        tok = shlex.split(segment, posix=True)
    except ValueError:
        tok = segment.split()
    tok = [t.strip("(){}") for t in tok]
    tok = [t for t in tok if t]
    out, skip = [], False
    for t in tok:
        if skip:
            skip = False
            continue
        m = REDIR.match(t)
        if m:
            skip = not m.group(1) and not t.endswith(tuple("0123456789"))   # „> plik” – cel w następnym słowie
            continue
        out.append(t)
    return out


def nazwa(tok: str) -> str:
    """Nazwa programu bez katalogu i .exe, małymi literami (Git.EXE, C:/…/git.exe → git)."""
    base = re.split(r"[\\/]", tok)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


# opcje prefiksów, po których następuje wartość (sudo -u x git …); inne opcje (sudo -n) wartości nie mają
OPCJE_PREFIKSOW = {"sudo": {"-u", "-g", "--user", "--group"}, "env": {"-u", "--unset"}, "nice": {"-n"},
                   "xargs": {"-n", "-L", "-P", "-I", "-d", "-s", "-E"}}


def bez_prefiksow(tok: list[str]) -> list[str]:
    """Zdejmuje prefiksy (rtk, &, env A=1, sudo, nice -n 5, xargs -n1 …) przed właściwym poleceniem."""
    while tok and (nazwa(tok[0]) in PREFIKSY or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok[0])):
        prefiks = nazwa(tok[0])
        rtk = prefiks == "rtk"
        tok = tok[1:]
        if rtk and tok and tok[0].lower() in RTK_PODPOLECENIA:   # rtk bypass git …, rtk proxy git …
            tok = tok[1:]
        while tok and (tok[0].startswith("-") or tok[0].isdigit()):
            if tok[0] in OPCJE_PREFIKSOW.get(prefiks, ()) and len(tok) > 1:
                tok = tok[1:]          # opcja z wartością (sudo -u x, env -u ZMIENNA, nice -n 5)
            tok = tok[1:]
    return tok


class Alias(Exception):
    """git -c alias.x=… – alias z wiersza poleceń mógłby ukryć dowolne podpolecenie."""


def git_cmd(tok: list[str]) -> tuple[str | None, list[str], str | None]:
    """(podpolecenie, argumenty, katalog z -C) dla segmentu zaczynającego się od git."""
    if not tok or nazwa(tok[0]) != "git":
        return None, [], None
    i, cdir = 1, None
    while i < len(tok) and tok[i].startswith("-"):
        opt = tok[i].split("=", 1)[0]
        val = tok[i].split("=", 1)[1] if "=" in tok[i] else (tok[i + 1] if i + 1 < len(tok) else "")
        if opt in ("-c", "--config-env") and val.lower().lstrip().startswith("alias."):
            raise Alias()
        if opt in OPCJE_Z_WARTOSCIA and "=" not in tok[i] and i + 1 < len(tok):
            if opt == "-C":
                cdir = tok[i + 1]
            i += 2
        else:
            i += 1
    if i >= len(tok):
        return None, [], cdir
    return tok[i].lower(), tok[i + 1:], cdir


def krotkie(args: list[str], letter: str) -> bool:
    return any(a.startswith("-") and not a.startswith("--") and letter in a[1:] for a in args)


def zawsze_blokuj(sub: str, args: list[str]) -> str | None:
    if sub == "push":
        if any(a == "--force" or a.startswith("--force-with-lease") or a == "--force-if-includes" for a in args) \
                or krotkie(args, "f") or any(a.startswith("+") for a in args):
            return "git push z wymuszeniem (--force / -f / --force-with-lease / +gałąź) jest zabroniony."
        if "--mirror" in args:
            return "git push --mirror jest zabroniony (nadpisuje i usuwa gałęzie na GitHubie)."
        if "--prune" in args:
            return "git push --prune jest zabroniony (usuwa gałęzie na GitHubie, także last-good)."
        if any("last-good" in a for a in args):
            return "Push do gałęzi last-good jest zabroniony (ustawia ją tylko automat publikacji)."
        pos = [a for a in args if not a.startswith("-")]
        if ("--delete" in args or krotkie(args, "d")) and any(a.split(":")[-1] in ("main", "refs/heads/main")
                                                               for a in pos[1:]) \
                or any(a.startswith(":") and a[1:] in ("main", "refs/heads/main") for a in pos[1:]):
            return "Usuwanie gałęzi main na GitHubie jest zabronione."
    if sub == "reset" and "--hard" in args:
        return "git reset --hard jest zabroniony (robi to tylko właściciel)."
    if sub == "clean" and ("--force" in args or krotkie(args, "f")):
        return "git clean -f jest zabroniony (robi to tylko właściciel)."
    if sub == "branch" and (krotkie(args, "D") or ("--delete" in args and ("--force" in args or krotkie(args, "f")))):
        return "git branch -D jest zabroniony (lokalne gałęzie usuwa tylko właściciel)."
    if sub == "update-ref" and ("-d" in args or "--delete" in args or "--stdin" in args):
        return "git update-ref -d / --stdin jest zabroniony (usuwa lub przestawia gałęzie z pominięciem zabezpieczeń)."
    if sub == "stash" and args and args[0].lower() in ("drop", "clear"):
        return "git stash drop / clear jest zabroniony (bezpowrotnie usuwa schowane zmiany – robi to tylko właściciel)."
    if sub == "config" and any(a.lower().startswith("alias.") for a in args) \
            and not any(a in ("--get", "--get-all", "--get-regexp", "-l", "--list") for a in args):
        return "Ustawianie aliasów git (git config alias.…) jest zabronione – alias mógłby ukryć zabronione polecenie."
    return None


def zapytaj_git(sub: str, args: list[str]) -> str | None:
    """Polecenia git, które mogą bezpowrotnie skasować niezapisane zmiany – pytamy właściciela."""
    if sub == "checkout" and ("--" in args or "." in args or "--force" in args or krotkie(args, "f")
                              or "-p" in args or "--patch" in args):
        return "git checkout -- / . / -f nadpisuje niezapisane zmiany w plikach – zatwierdź, jeśli to zamierzone."
    if sub == "switch" and ("--discard-changes" in args or "--force" in args or krotkie(args, "f")):
        return "git switch --discard-changes / -f nadpisuje niezapisane zmiany w plikach – zatwierdź, jeśli to zamierzone."
    if sub == "restore":
        tylko_stage = ("--staged" in args or krotkie(args, "S")) and not ("--worktree" in args or krotkie(args, "W"))
        if not tylko_stage:
            return "git restore nadpisuje niezapisane zmiany w plikach – zatwierdź, jeśli to zamierzone."
    return None


GH_ZAPIS = {"post", "put", "patch", "delete"}


def zapytaj_gh(tok: list[str]) -> str | None:
    """gh api zmieniające repozytorium (refy, gałęzie, reguły…) i gh repo delete/rename/archive – pytamy."""
    if len(tok) < 2 or nazwa(tok[0]) != "gh":
        return None
    sub = tok[1].lower()
    if sub == "repo" and len(tok) > 2 and tok[2].lower() in ("delete", "rename", "archive", "edit"):
        return f"gh repo {tok[2].lower()} zmienia repozytorium na GitHubie – zatwierdź, jeśli to zamierzone."
    if sub != "api":
        return None
    args = tok[2:]
    metoda = None
    for i, a in enumerate(args):
        if a in ("-X", "--method") and i + 1 < len(args):
            metoda = args[i + 1].lower()
        elif a.startswith("--method="):
            metoda = a.split("=", 1)[1].lower()
        elif a.startswith("-X") and len(a) > 2:
            metoda = a[2:].lower()
    pola = any(a in ("-f", "-F", "--field", "--raw-field", "--input") or a.startswith(("--field=", "--raw-field=",
                                                                                       "--input="))
               for a in args)
    if any(a.lower() == "graphql" for a in args):
        if any("mutation" in a.lower() for a in args):
            return "gh api graphql z mutacją zmienia dane na GitHubie – zatwierdź, jeśli to zamierzone."
        return None
    if metoda in GH_ZAPIS or (metoda is None and pola):
        cel = next((a for a in args if not a.startswith("-") and "/" in a), "?")
        return (f"gh api {(metoda or 'post').upper()} {cel} zmienia dane na GitHubie (np. gałęzie, refy, reguły) – "
                f"zatwierdź, jeśli to zamierzone.")
    return None


def zakres_push(cwd: str, args: list[str], scalone: list[str] | None = None) -> list[str]:
    """Argumenty dla git log: commity wysyłane tym pushem, których nie ma na zdalnym."""
    if "--delete" in args or krotkie(args, "d"):
        return []
    pos = [a for a in args if not a.startswith("-")]
    remote = pos[0] if pos else "origin"
    if "--all" in args or "--mirror" in args:
        srcs = ["--branches"]
    else:
        srcs = [r.split(":", 1)[0] or "HEAD" for r in pos[1:]] or ["HEAD"]
        srcs = [s for s in srcs if s]
    # gałęzie scalane wcześniej w tym samym poleceniu (git merge X && git push) – też sprawdzane
    return [*srcs, *(scalone or []), "--not", f"--remotes={remote}"]


def nowe_pliki(cwd: str) -> list[tuple[str, str]]:
    """Nieśledzone pliki (trafią do commita po „git add”): nazwy i treść."""
    found = []
    for path in git(cwd, "ls-files", "--others", "--exclude-standard").splitlines():
        kind = zly_plik(path)
        if kind:
            found.append((path, kind))
            continue
        full = os.path.join(cwd, path)
        try:
            if os.path.getsize(full) > 1_000_000:
                continue
            with open(full, "rb") as f:
                text = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        for line in text.splitlines():
            kind = znajdz_sekret(line)
            if kind:
                found.append((path, kind))
                break
    return found


def sprawdz_commit(cwd: str, args: list[str], add_przed: bool) -> list[tuple[str, str]]:
    found = []
    for path in git(cwd, "diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines():
        kind = zly_plik(path)
        if kind:
            found.append((path, kind))
    found += skanuj_diff(git(cwd, "diff", "--cached", "-U0", "--no-color", "--no-ext-diff"))
    if add_przed or krotkie(args, "a") or "--all" in args:
        if not git(cwd, "rev-parse", "--verify", "-q", "HEAD", wymagane=False):   # repo bez commitów
            return found + nowe_pliki(cwd)
        for path in git(cwd, "diff", "HEAD", "--name-only", "--diff-filter=ACMR").splitlines():
            kind = zly_plik(path)
            if kind:
                found.append((path, kind))
        found += skanuj_diff(git(cwd, "diff", "HEAD", "-U0", "--no-color", "--no-ext-diff"))
        found += nowe_pliki(cwd)
    return found


def sprawdz_push(cwd: str, args: list[str], scalone: list[str] | None = None) -> list[tuple[str, str]]:
    # scalana gałąź, której nie ma, i tak zatrzyma git merge (&&) – nie blokujemy z jej powodu
    scalone = [s for s in (scalone or []) if git(cwd, "rev-parse", "--verify", "-q", s, wymagane=False)]
    rng = zakres_push(cwd, args, scalone)
    if not rng:
        return []
    found = []
    for path in git(cwd, "log", "--name-only", "--diff-filter=ACMR", "--format=", *rng).splitlines():
        kind = zly_plik(path.strip())
        if path.strip() and kind:
            found.append((path.strip(), kind))
    found += skanuj_diff(git(cwd, "log", "-p", "-U0", "--no-color", "--no-ext-diff", "--format=", *rng))
    return found


def wewnetrzne(tok: list[str]) -> tuple[str | None, str | None]:
    """Treść polecenia uruchamianego przez inną powłokę: (polecenie, None) albo (None, powód pytania)."""
    prog = nazwa(tok[0])
    rest = tok[1:]
    if prog in POWLOKI_C:
        for i, a in enumerate(rest):
            if re.match(r"^-[a-zA-Z]*c[a-zA-Z]*$", a) and i + 1 < len(rest):
                return rest[i + 1], None
        return None, None
    if prog in POWLOKI_PS:
        for i, a in enumerate(rest):
            low = a.lower()
            if low in ("-e", "-ec", "-enc") or (low.startswith("-e") and "-encodedcommand".startswith(low) and len(low) > 3):
                return None, "powershell -EncodedCommand – treści polecenia nie da się sprawdzić."
            if low == "-c" or (len(low) > 2 and "-command".startswith(low)):
                return " ".join(rest[i + 1:]), None
        return None, None
    if prog == "cmd":
        for i, a in enumerate(rest):
            if a.lower() in ("/c", "/k", "/r"):
                return " ".join(rest[i + 1:]), None
        return None, None
    if prog in ("eval", "iex", "invoke-expression"):
        return " ".join(rest), None
    return None, None


def normalizuj(command: str) -> str:
    """Łączy linie kontynuowane (` albo \\ na końcu linii) i zamienia pełną ścieżkę git.exe na „git”."""
    command = heredoc(command, POWLOKI_C | POWLOKI_PS | {"cmd"}, set())
    command = re.sub(r"[`\\]\r?\n", " ", command)
    for rx in GIT_SCIEZKA:
        command = rx.sub(" git ", command)
    return command


def ocen(command: str, cwd: str | None, glebokosc: int = 0) -> tuple[str | None, str | None]:
    """("blokada", powód) / ("pytanie", powód) / (None, None)."""
    if glebokosc > 4:
        return "pytanie", "zbyt głęboko zagnieżdżone polecenie – nie da się go sprawdzić."
    cur, add_przed, scalone = cwd, False, []
    pytanie = None
    for seg in SEP.split(normalizuj(command)):
        tok = bez_prefiksow(tokens(seg.strip()))
        if not tok:
            continue
        if nazwa(tok[0]) in ("cd", "set-location", "pushd", "sl", "chdir"):
            cur = katalog(cur, tok[-1]) if len(tok) > 1 else None
            continue
        inner, pyt = wewnetrzne(tok)
        if pyt:
            pytanie = pytanie or pyt
        if inner:
            k, p = ocen(inner, cur, glebokosc + 1)
            if k == "blokada":
                return k, p
            pytanie = pytanie or p
            continue
        pyt = zapytaj_gh(tok)
        if pyt:
            pytanie = pytanie or pyt
            continue
        try:
            sub, args, cdir = git_cmd(tok)
        except Alias:
            return "blokada", "aliasy git z wiersza poleceń (git -c alias.…) są zabronione – mogłyby ukryć zabronione polecenie."
        if not sub:
            continue
        where = katalog(cur, cdir) if cdir else cur
        powod = zawsze_blokuj(sub, args)
        if powod:
            return "blokada", powod
        pytanie = pytanie or zapytaj_git(sub, args)
        if sub == "add":
            add_przed = True
        elif sub == "merge":
            scalone += [a for a in args if not a.startswith("-")][-1:]
        elif sub in ("commit", "push"):
            found = sprawdz_commit(where, args, add_przed) if sub == "commit" else sprawdz_push(where, args, scalone)
            if found:
                lista = "; ".join(f"{p}: {k}" for p, k in found[:5])
                more = f" (i {len(found) - 5} więcej)" if len(found) > 5 else ""
                co = "Commit" if sub == "commit" else "Push"
                return "blokada", (f"{co} zablokowany – możliwy sekret: {lista}{more}. Usuń go ze zmian; jeśli to "
                                   f"fałszywy alarm, dopisz wyjątek do DOZWOLONE w scripts/hooks/straz_git.py.")
    return ("pytanie", pytanie) if pytanie else (None, None)


def decyzja(command: str, cwd: str) -> str | None:
    """Powód blokady albo None (przepuść albo tylko pytanie)."""
    k, p = ocen(command, cwd)
    return p if k == "blokada" else None


def pytanie(command: str, cwd: str) -> str | None:
    """Powód pytania właściciela albo None."""
    k, p = ocen(command, cwd)
    return p if k == "pytanie" else None


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return 0
    command = str((data.get("tool_input") or {}).get("command") or "")
    if not re.search(r"git|\bgh\b|-e(?:nc|c)?\b|-encodedcommand", command, re.I):
        return 0
    cwd = data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        rodzaj, powod = ocen(command, cwd)
    except Exception as e:            # noqa: BLE001 – błąd sprawdzania commita/pusha = blokada
        opis = str(e) if isinstance(e, BladSprawdzania) else type(e).__name__
        rodzaj, powod = "blokada", (f"nie udało się sprawdzić zmian przed git commit / git push ({opis}). "
                                    f"Uruchom polecenie git osobno, w katalogu repozytorium (bez cd ze zmiennymi).")
    if rodzaj == "blokada":
        sys.stderr.reconfigure(encoding="utf-8")
        sys.stderr.write(f"Strażnik git: {powod}\n")
        return 2
    if rodzaj == "pytanie":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"Strażnik git: {powod}",
        }}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
