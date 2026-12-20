"""Wspólne reguły plików krytycznych Typer49 (hook pliki_krytyczne.py: Edit/Write, Bash/PowerShell, Supabase MCP).

Nowy plik krytyczny = nowa reguła w KRYTYCZNE (jedno miejsce dla wszystkich hooków).
Tylko biblioteka standardowa.
"""
from __future__ import annotations

import os
import re

# (regex na ścieżce względem katalogu projektu, z „/”, opis do pytania)
KRYTYCZNE = [
    (re.compile(r"^supabase/.+\.sql$", re.I), "plik SQL bazy Supabase"),
    (re.compile(r"^privacy\.html$", re.I), "polityka prywatności (RODO)"),
    (re.compile(r"^\.well-known/assetlinks\.json$", re.I), "Digital Asset Links aplikacji Android"),
    (re.compile(r"^\.github/workflows/", re.I), "automat GitHub Actions (publikacja, Strażnik)"),
    (re.compile(r"^CNAME$"), "domena strony (CNAME)"),
    (re.compile(r"^manifest\.webmanifest$", re.I), "manifest aplikacji (PWA / Google Play)"),
    (re.compile(r"billing|payment|platnos|płatnoś", re.I), "plik płatności"),
]
# Katalogi z plikami krytycznymi – kopiowanie / przenoszenie DO nich też pyta (cp x.sql supabase/).
KATALOGI = {"supabase": "katalog plików SQL bazy", ".github": "katalog automatów GitHub Actions",
            ".github/workflows": "katalog automatów GitHub Actions", ".well-known": "katalog Digital Asset Links"}

MSYS = re.compile(r"^/([A-Za-z])(?:/|$)")


def msys_na_windows(arg: str) -> str:
    """Ścieżka Git Bash /c/Users/... → C:/Users/... (tylko w Windows; inne bez zmian)."""
    if os.name != "nt":
        return arg
    m = MSYS.match(arg)
    return f"{m.group(1).upper()}:/" + arg[m.end():] if m else arg


def wzgledna(path: str, root: str, cur: str | None = None) -> str | None:
    """Ścieżka względem projektu z „/”, albo None, gdy plik jest poza projektem.

    cur – katalog, względem którego liczona jest ścieżka względna (domyślnie katalog projektu)."""
    if not path:
        return None
    path = msys_na_windows(os.path.expanduser(path))
    orig = os.path.abspath(os.path.join(cur or root, path))
    full = os.path.normcase(orig)
    base = os.path.normcase(os.path.abspath(root))
    try:
        rel = os.path.relpath(full, base)
    except ValueError:                 # inny dysk w Windows
        return None
    if rel == os.curdir or rel.startswith(os.pardir):
        return None
    # normcase zmienia wielkość liter w Windows – odtwórz oryginalną końcówkę ścieżki
    return orig[len(orig) - len(rel):].replace("\\", "/")


def opis(rel: str) -> str | None:
    for rx, what in KRYTYCZNE:
        if rx.search(rel):
            return what
    return None


# Podpolecenia rtk, po których następuje całe inne polecenie (rtk bypass git …, rtk proxy cp …).
RTK_PODPOLECENIA = {"proxy", "bypass", "test", "err", "summary"}

# << TAG (bez here-string <<< i przesunięcia bitowego $((1<<n)))
HEREDOC = re.compile(r"""(?<![<$(\d])<<(?!<)(-?)\s*(["']?)([A-Za-z_][A-Za-z0-9_]*)\2""")
# do treści dociera też potok: cat <<'EOF' | bash, … | iex
POWLOKI_STDIN = {"iex", "invoke-expression"}


def _program(fragment: str) -> str:
    slowa = fragment.split()
    while slowa and (slowa[0].lower() in {"rtk", "&", "command", "env", "sudo", "exec", "time"} | RTK_PODPOLECENIA
                     or "=" in slowa[0] or slowa[0].startswith("-")):
        slowa = slowa[1:]
    return re.split(r"[\\/]", slowa[0].strip("\"'(){}"))[-1].lower().removesuffix(".exe") if slowa else ""


def heredoc(command: str, powloki: set[str], interpretery: set[str]) -> str:
    """Treść heredoc (<<'EOF' … EOF). Gdy trafia do powłoki (bash <<EOF albo cat <<EOF | bash) – zostaje
    (linie = polecenia); do interpretera (python - <<EOF, … | node) – jest doklejana do linii polecenia jako
    jeden segment (bez separatorów); do innych (cat > plik, git commit -F -, tee) – jest pomijana, to tekst, nie
    polecenia (np. opis commitu z „git push --force”). Bez linii zamykającej – nic nie jest pomijane."""
    powloki = powloki | POWLOKI_STDIN
    lines = command.split("\n")
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        m = HEREDOC.search(line)
        if not m:
            out.append(line)
            i += 1
            continue
        tag, dash = m.group(3), m.group(1)
        j = i + 1
        while j < len(lines) and (lines[j].lstrip("\t") if dash else lines[j]).rstrip("\r") != tag:
            j += 1
        if j >= len(lines):           # brak linii zamykającej – to nie jest (pełny) heredoc
            out.append(line)
            i += 1
            continue
        body = lines[i + 1:j]
        progs = {_program(re.split(r"&&|\|\||[;|]", line[:m.start()])[-1])}
        progs |= {_program(f) for f in re.split(r"\|", line[m.end():])[1:]}     # potoki po << TAG
        if progs & powloki:
            out += [line, *body]
        elif progs & interpretery:
            out.append(line + " " + re.sub(r"&&|\|\||[;|&`\n]|\$\(", " ", " ".join(body)))
        else:
            out.append(line)
        i = j + 1
    return "\n".join(out)


def opis_lub_katalog(rel: str) -> str | None:
    """Jak opis(), ale też katalog z plikami krytycznymi (cel kopiowania / przenoszenia)."""
    return opis(rel) or KATALOGI.get(rel.rstrip("/").lower())
