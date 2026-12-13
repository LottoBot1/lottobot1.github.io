#!/usr/bin/env python3
"""Hook Claude Code (PreToolUse, Bash/PowerShell): strażnik poleceń git w Typer49.

Czyta z stdin JSON hooka ({"tool_name", "tool_input": {"command"}, "cwd", ...}).
- Zawsze blokuje: git push z --force / -f / --force-with-lease / +refspec, push do last-good,
  git reset --hard, git clean -f, git branch -D.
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

SEP = re.compile(r"&&|\|\||[;|\n]")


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


def git_cmd(tok: list[str]) -> tuple[str | None, list[str], str | None]:
    """(podpolecenie, argumenty, katalog z -C) dla segmentu zaczynającego się od git."""
    if not tok or tok[0].lower() not in ("git", "git.exe"):
        return None, [], None
    i, cdir = 1, None
    while i < len(tok) and tok[i].startswith("-"):
        if tok[i] in ("-C", "-c") and i + 1 < len(tok):
            if tok[i] == "-C":
                cdir = tok[i + 1]
            i += 2
        else:
            i += 1
    if i >= len(tok):
        return None, [], cdir
    return tok[i], tok[i + 1:], cdir


def krotkie(args: list[str], letter: str) -> bool:
    return any(a.startswith("-") and not a.startswith("--") and letter in a[1:] for a in args)


def zawsze_blokuj(sub: str, args: list[str]) -> str | None:
    if sub == "push":
        if any(a == "--force" or a.startswith("--force-with-lease") or a == "--force-if-includes" for a in args) \
                or krotkie(args, "f") or any(a.startswith("+") for a in args):
            return "git push z wymuszeniem (--force / -f / --force-with-lease / +gałąź) jest zabroniony."
        if any("last-good" in a for a in args):
            return "Push do gałęzi last-good jest zabroniony (ustawia ją tylko automat publikacji)."
    if sub == "reset" and "--hard" in args:
        return "git reset --hard jest zabroniony (robi to tylko właściciel)."
    if sub == "clean" and ("--force" in args or krotkie(args, "f")):
        return "git clean -f jest zabroniony (robi to tylko właściciel)."
    if sub == "branch" and (krotkie(args, "D") or ("--delete" in args and ("--force" in args or krotkie(args, "f")))):
        return "git branch -D jest zabroniony (lokalne gałęzie usuwa tylko właściciel)."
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


def decyzja(command: str, cwd: str) -> str | None:
    """Powód blokady albo None (przepuść)."""
    cur, add_przed, scalone = cwd, False, []
    for seg in SEP.split(command):
        tok = tokens(seg.strip())
        if not tok:
            continue
        if tok[0].lower() in ("cd", "set-location", "pushd", "sl"):
            cur = katalog(cur, tok[-1]) if len(tok) > 1 else None
            continue
        sub, args, cdir = git_cmd(tok)
        if not sub:
            continue
        where = katalog(cur, cdir) if cdir else cur
        powod = zawsze_blokuj(sub, args)
        if powod:
            return powod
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
                return (f"{co} zablokowany – możliwy sekret: {lista}{more}. Usuń go ze zmian; jeśli to fałszywy alarm, "
                        f"dopisz wyjątek do DOZWOLONE w scripts/hooks/straz_git.py.")
    return None


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return 0
    command = str((data.get("tool_input") or {}).get("command") or "")
    if "git" not in command:
        return 0
    cwd = data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        powod = decyzja(command, cwd)
    except Exception as e:            # noqa: BLE001 – błąd sprawdzania commita/pusha = blokada
        opis = str(e) if isinstance(e, BladSprawdzania) else type(e).__name__
        powod = (f"nie udało się sprawdzić zmian przed git commit / git push ({opis}). "
                 f"Uruchom polecenie git osobno, w katalogu repozytorium (bez cd ze zmiennymi).")
    if powod:
        sys.stderr.reconfigure(encoding="utf-8")
        sys.stderr.write(f"Strażnik git: {powod}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
