#!/usr/bin/env python3
"""Hook Claude Code (PreToolUse): pliki krytyczne i zmiany w bazie Typer49 – decyzja „ask”.

Rejestrowany dla trzech grup narzędzi (.claude/settings.json):
- Edit|Write|MultiEdit|NotebookEdit – edycja pliku z listy KRYTYCZNE (krytyczne.py);
- Bash|PowerShell – zapis do pliku krytycznego poleceniem powłoki: przekierowanie > / >>, tee, sed -i,
  perl -i, cp/mv/Copy-Item/Move-Item…, Set-Content/Out-File/Add-Content, [IO.File]::Write…,
  python/node/bash/pwsh… z nazwą pliku krytycznego, git checkout/restore/apply pliku krytycznego;
- Supabase MCP – każda akcja poza odczytem (list_*, get_*, search_*, query_logs, generate_typescript_types),
  m.in. apply_migration, deploy_edge_function, create_edge_function_secret, gałęzie, pauza; execute_sql,
  gdy zapytanie nie jest samym odczytem (SELECT) albo ma ponad LIMIT_SQL znaków.
Wejście hooka puste, nieczytelne albo niepełne = też „ask” (WejscieNieczytelne), nigdy cicha zgoda.
Właściciel zatwierdza każdą taką operację. Pozostałe: brak decyzji (zwykłe uprawnienia).
Odczyt plików krytycznych (cat, grep, sed -n, git diff, testy) nie pyta. Tylko biblioteka standardowa.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from krytyczne import (KRYTYCZNE, RTK_PODPOLECENIA, heredoc, opis, opis_lub_katalog,  # noqa: E402,F401
                       wzgledna)  # KRYTYCZNE – dla testów

# ---------- Edit / Write ----------


def decyzja_pliku(ti: dict, root: str) -> str | None:
    rel = wzgledna(str(ti.get("file_path") or ti.get("notebook_path") or ""), root)
    what = opis(rel) if rel else None
    return f"Plik krytyczny ({what}): {rel} – właściciel zatwierdza każdą edycję." if what else None


# ---------- Bash / PowerShell ----------

SEP = re.compile(r"&&|\|\||(?<![>&\d])&(?![>&\d])|[;|\n]")
# przekierowanie do pliku: >plik, > plik, >>plik, 2>plik, &>plik (nie 2>&1)
REDIR_OUT = re.compile(r"""(?:^|[^<>&\d-])(?:\d|&)?>>?\|?(?!&)\s*(["']?)([^\s"'|;&<>()]+)\1""")
REDIR_IN = re.compile(r"""<\s*(["']?)[^\s"'|;&<>()]+\1""")
SCIEZKA = re.compile(r"""[A-Za-z]:[\\/][^\s"'|;&<>(),]*|[^\s"'|;&<>(),=]+""")
PISZACE = {
    "tee", "cp", "mv", "install", "rsync", "ln", "dd", "truncate", "touch", "copy", "move", "xcopy", "robocopy",
    "ren", "rename", "rm", "del", "erase", "unlink", "shred",
    "set-content", "add-content", "out-file", "clear-content", "new-item", "copy-item", "move-item",
    "rename-item", "remove-item", "sc", "ac", "cpi", "mi", "rni", "ni", "ri", "clc",
}
INTERPRETERY = {"python", "python3", "py", "node", "deno", "bun", "ruby", "perl", "php", "bash", "sh", "zsh",
                "pwsh", "powershell", "cmd", "invoke-expression", "iex"}
PREFIKSY = {"rtk", "&", "command", "env", "sudo", "exec", "nohup", "time", "xargs", "call", "start"}
NET_IO = re.compile(r"\[(?:system\.)?io\.file\]::\s*(?:write|append|copy|move|delete|replace|create|open)|"
                    r"writealltext|writealllines|writeallbytes|appendalltext|appendalllines", re.I)
KOPIUJACE = {"cp", "copy", "copy-item", "cpi", "xcopy", "robocopy", "install", "rsync"}


def cel_kopii(args: list[str], cmd: str = "cp") -> str:
    """Cel kopiowania (kopia Z pliku krytycznego nie pyta): -Destination, -t / --target-directory (GNU cp),
    2. argument robocopy (robocopy źródło cel pliki), inaczej ostatni argument."""
    for i, a in enumerate(args):
        if a.lower() in ("-destination", "-dest", "-t", "--target-directory") and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--target-directory="):
            return a.split("=", 1)[1]
    pos = [a for a in args if not a.startswith("-") and not (cmd == "robocopy" and a.startswith("/"))]
    if cmd == "robocopy":
        return pos[1] if len(pos) > 1 else ""
    return pos[-1] if pos else ""


GIT_PISZACE = {"checkout", "restore", "apply", "am", "mv", "rm", "stash"}


def slowa(segment: str) -> list[str]:
    try:
        tok = shlex.split(segment, posix=True)
    except ValueError:
        tok = segment.split()
    tok = [t.strip("(){}") for t in tok]
    return [t for t in tok if t]


def nazwa(tok: str) -> str:
    base = re.split(r"[\\/]", tok)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


# opcje prefiksów, po których następuje wartość (sudo -u x git …); inne opcje (sudo -n) wartości nie mają
OPCJE_PREFIKSOW = {"sudo": {"-u", "-g", "--user", "--group"}, "env": {"-u", "--unset"}, "nice": {"-n"},
                   "xargs": {"-n", "-L", "-P", "-I", "-d", "-s", "-E"}}


def bez_prefiksow(tok: list[str]) -> list[str]:
    """Zdejmuje prefiksy z opcjami (rtk bypass, env -i, sudo -u x, VAR=1 …) przed właściwym poleceniem."""
    while tok and (nazwa(tok[0]) in PREFIKSY or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok[0])):
        prefiks = nazwa(tok[0])
        rtk = prefiks == "rtk"
        tok = tok[1:]
        if rtk and tok and tok[0].lower() in RTK_PODPOLECENIA:
            tok = tok[1:]
        while tok and (tok[0].startswith("-") or tok[0].isdigit()):
            if tok[0] in OPCJE_PREFIKSOW.get(prefiks, ()) and len(tok) > 1:
                tok = tok[1:]          # opcja z wartością (sudo -u x, env -u ZMIENNA, nice -n 5)
            tok = tok[1:]
    return tok


def krytyczne_w(text: str, root: str, cur: str | None, katalogi: bool = False) -> list[tuple[str, str]]:
    found = []
    for m in SCIEZKA.finditer(text):
        cand = m.group(0).strip(".,:") if not m.group(0).startswith(".") else m.group(0).rstrip(",:")
        if not cand or cand.startswith("-") and not cand.startswith("--"):
            continue
        cand = cand.split("=", 1)[-1] if cand.startswith("--") else cand
        rel = wzgledna(cand, root, cur)
        what = (opis_lub_katalog(rel) if katalogi else opis(rel)) if rel else None
        if what and (rel, what) not in found:
            found.append((rel, what))
    return found


def katalog_po_cd(cur: str | None, arg: str) -> str | None:
    if cur is None or not arg or arg == "-" or "$" in arg or "%" in arg:
        return None
    from krytyczne import msys_na_windows
    return os.path.normpath(os.path.join(cur, msys_na_windows(os.path.expanduser(arg))))


def decyzja_powloki(command: str, root: str, cwd: str | None) -> str | None:
    cur = cwd or root
    command = heredoc(command, {"bash", "sh", "zsh", "pwsh", "powershell", "cmd"},
                      {"python", "python3", "py", "node", "deno", "bun", "ruby", "perl", "php"})
    for seg in SEP.split(command):
        seg = seg.strip()
        if not seg:
            continue
        tok = bez_prefiksow(slowa(seg))
        if not tok:
            continue
        cmd = nazwa(tok[0])
        if cmd in ("cd", "set-location", "pushd", "sl", "chdir"):
            cur = katalog_po_cd(cur, tok[-1]) if len(tok) > 1 else None
            if cur is None:
                cur = root            # nieznany katalog – sprawdzamy dalej względem projektu
            continue
        trafione: list[tuple[str, str]] = []
        for m in REDIR_OUT.finditer(seg):
            trafione += krytyczne_w(m.group(2), root, cur)
        bez_wejscia = REDIR_IN.sub(" ", seg)
        if not trafione:
            pisze = (
                cmd in PISZACE
                or (cmd == "sed" and any(re.match(r"^-(?:[a-zA-Z]*i|-in-place)", t) for t in tok[1:]))
                or (cmd == "perl" and any(re.match(r"^-[a-zA-Z]*i", t) for t in tok[1:]))
                or cmd in INTERPRETERY
                or bool(NET_IO.search(seg))
                or (cmd == "git" and len(tok) > 1 and tok[1].lower() in GIT_PISZACE)
                or any(nazwa(t) in ("set-content", "add-content", "out-file", "tee-object") for t in tok)
            )
            if pisze:
                tekst = bez_wejscia if cmd == "git" or NET_IO.search(seg) else " ".join(tok[1:])
                if cmd in KOPIUJACE:
                    tekst = cel_kopii(tok[1:], cmd)
                trafione = krytyczne_w(tekst, root, cur, katalogi=cmd in PISZACE)
        if trafione:
            lista = ", ".join(f"{rel} ({what})" for rel, what in trafione[:3])
            return f"Polecenie może zmienić plik krytyczny: {lista} – właściciel zatwierdza każdą zmianę."
    return None


# ---------- Supabase MCP ----------

ZAWSZE_MCP = {"apply_migration", "deploy_edge_function", "create_edge_function_secret", "delete_edge_function",
              "create_branch", "delete_branch", "merge_branch", "reset_branch", "rebase_branch",
              "pause_project", "restore_project", "create_project"}
# akcje tylko do odczytu (poza list_*, get_*, search_*); każda inna akcja Supabase MCP pyta
ODCZYT_MCP = {"query_logs", "generate_typescript_types"}
ODCZYT_START = re.compile(r"^(?:select|with|explain|show|table|values)\b", re.I)
ZMIANA = re.compile(
    r"\b(?:insert|update|delete|merge|upsert|truncate|alter|create|drop|grant|revoke|comment|call|do|copy|vacuum|"
    r"analyze|refresh|lock|reindex|cluster|security|import|set|reset|discard|listen|notify|unlisten|prepare|"
    r"execute|deallocate|begin|commit|rollback|savepoint|abort|into|checkpoint)\b", re.I)
# wywołania funkcji ze skutkami (pg_cron, pg_net, Vault, administracja) i funkcje projektu, które coś zmieniają
FUNKCJE_SKUTKI = re.compile(
    r"\b(?:cron|net|vault|auth|storage|extensions|supabase_functions|realtime|pgsodium)\s*\.\s*\w+\s*\(|"
    r"\b(?:dblink\w*|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|setval|nextval|lo_\w+|pg_advisory\w*|"
    r"set_config|pg_notify|pg_switch_wal|pg_rotate_logfile|pg_create\w*|pg_drop\w*|pg_promote|pg_file_\w+|"
    r"pg_stat_reset\w*|pg_logical_\w+|pg_replication_\w+|txid_current|"
    r"(?:query|table|schema|database|cursor)_to_xml\w*|"      # wykonują zapytanie lub czytają tabelę podaną w tekście
    r"ts_stat|ts_rewrite|"                                    # też wykonują zapytanie podane w tekście
    r"accept_group_rules|create_group|delete_my_account|draws_night_tick|join_group|process_draws|push_draw_check|"
    r"push_subscribe|push_test|request_draws|sessions_cleanup|bets_limit|bets_ranked|handle_new_user|reports_limit|"
    r"gh_dispatch_log_refresh|github_dispatch|github_tick)"
    r"\s*\(", re.I)
# odczyt, który pokazuje sekrety: schemat vault oraz kolejka wysyłek pg_net (nagłówki z tokenem i hasłem powiadomień)
SEKRETY = re.compile(r"\bvault\s*\.|\bdecrypted_secrets\b|\bhttp_request_queue\b", re.I)


# Dłuższe zapytanie = pytanie od razu, bez analizy: hook ma 10 s, a po przekroczeniu czasu pytania mogłoby nie być.
LIMIT_SQL = 200_000


class NiejasnySql(ValueError):
    """Zapytania nie da się jednoznacznie podzielić na teksty, komentarze i kod – hook pyta właściciela."""


# Zasady jak w lekserze PostgreSQL: znaki spoza ASCII są literami nazw, komentarz -- kończy \n albo \r.
_NAZWA = re.compile(r"[A-Za-z_\x80-\U0010ffff][A-Za-z0-9_$\x80-\U0010ffff]*")
_LICZBA = re.compile(r"0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|"
                     r"[0-9][0-9_]*(?:\.[0-9_]*)?(?:[eE][+-]?[0-9][0-9_]*)?")
_DOLAR = re.compile(r"\$(?:[A-Za-z_\x80-\U0010ffff][A-Za-z0-9_\x80-\U0010ffff]*)?\$")
_KOMENTARZ_LINII = re.compile(r"--[^\n\r]*")
_KOMENTARZ_ZNAK = re.compile(r"/\*|\*/")
# 'a'<nowa linia>'b' to jeden tekst; po E'…' dalsza część nadal ma \' (komentarze -- pomiędzy są dozwolone)
_CIAG_DALSZY = re.compile(r"(?:[ \t\f\v]|--[^\n\r]*(?=[\n\r]))*[\n\r](?:[ \t\n\r\f\v]|--[^\n\r]*[\n\r])*'")
_KONIEC_TEKSTU = {False: re.compile(r"'"), True: re.compile(r"['\\]")}


def _koniec_tekstu(sql: str, i: int, ukosnik: bool) -> int:
    """i = pozycja za otwierającym apostrofem; zwraca pozycję za całym tekstem ('' w środku, \\x przy E'…')."""
    while True:
        m = _KONIEC_TEKSTU[ukosnik].search(sql, i)
        if not m:
            raise NiejasnySql("niezamknięty tekst")
        i = m.end()
        if m.group() == "\\":
            i += 1                                       # \' \\ \n … – następny znak należy do tekstu
        elif sql.startswith("'", i):
            i += 1                                       # ''
        else:
            dalej = _CIAG_DALSZY.match(sql, i) if ukosnik else None
            if not dalej:
                return i
            i = dalej.end()


def _koniec_cudzyslowu(sql: str, i: int) -> int:
    while True:
        i = sql.find('"', i) + 1
        if not i:
            raise NiejasnySql("niezamknięty cudzysłów")
        if not sql.startswith('"', i):
            return i
        i += 1                                           # ""


def _koniec_komentarza(sql: str, i: int) -> int:
    glebokosc = 1
    while glebokosc:
        m = _KOMENTARZ_ZNAK.search(sql, i)
        if not m:
            raise NiejasnySql("niezamknięty komentarz")
        glebokosc += 1 if m.group() == "/*" else -1
        i = m.end()
    return i


def bez_komentarzy_i_tekstow(sql: str, cudzyslow: str = " x ") -> str:
    """Jeden przebieg od lewej: tekst, cudzysłów, $$ … $$ i komentarz w kolejności występowania, więc '--' albo '/*'
    w tekście niczego nie ukrywa. Element niezamknięty lub niejasny = NiejasnySql.

    cudzyslow = czym zastąpić identyfikator w cudzysłowie (r"\\1" = sama nazwa, bez cudzysłowu)."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c == "'":
            i = _koniec_tekstu(sql, i + 1, False)
            out.append(" '' ")
        elif c == '"':
            j = _koniec_cudzyslowu(sql, i + 1)
            # spacje: from"vault".x to dwa słowa, nie „fromvault”
            out.append(" " + cudzyslow.replace(r"\1", sql[i + 1:j - 1]) + " ")
            i = j
        elif c == "$":
            m = _DOLAR.match(sql, i)
            j = sql.find(m.group(), m.end()) if m else -1
            if j < 0:
                raise NiejasnySql("niejasny znak $ albo niezamknięty tekst $$")
            i = j + len(m.group())
            out.append(" '' ")
        elif sql.startswith("--", i):
            i = _KOMENTARZ_LINII.match(sql, i).end()
            out.append(" ")
        elif sql.startswith("/*", i):
            i = _koniec_komentarza(sql, i + 2)
            out.append(" ")
        elif m := _NAZWA.match(sql, i):
            i = m.end()
            if m.group() in ("e", "E") and sql.startswith("'", i):
                i = _koniec_tekstu(sql, i + 1, True)
                out.append(" '' ")
            elif m.group() in ("u", "U") and sql.startswith('&"', i):
                raise NiejasnySql('nazwa zapisana kodami Unicode (U&"…")')
            else:
                out.append(m.group())
        elif m := _LICZBA.match(sql, i):
            i = m.end()
            if _NAZWA.match(sql, i) or sql.startswith("$", i):
                raise NiejasnySql("litery przyklejone do liczby")
            out.append(m.group())
        else:
            out.append(c)
            i += 1
    return "".join(out)


def tylko_odczyt(sql: str) -> bool:
    try:
        nazwy = bez_komentarzy_i_tekstow(sql, r"\1")      # "vault"."decrypted_secrets", public."github_dispatch"(…)
        czysty = bez_komentarzy_i_tekstow(sql)
    except NiejasnySql:
        return False
    if FUNKCJE_SKUTKI.search(nazwy) or SEKRETY.search(nazwy):
        return False
    zdania = [z.strip().lstrip("(").strip() for z in czysty.split(";")]
    zdania = [z for z in zdania if z]
    if not zdania:
        return False
    for z in zdania:
        if not ODCZYT_START.match(z) or ZMIANA.search(z) \
                or re.search(r"\bfor\s+(?:update|share|no\s+key|key)\b", z, re.I):
            return False
    return True


def decyzja_mcp(tool: str, ti: dict) -> str | None:
    if "supabase" not in tool.lower():
        return None
    akcja = tool.rsplit("__", 1)[-1]
    if akcja in ZAWSZE_MCP or not (akcja == "execute_sql" or akcja in ODCZYT_MCP
                                   or akcja.startswith(("list_", "get_", "search_"))):
        return f"Zmiana w Supabase ({akcja}) – właściciel zatwierdza każdą zmianę w bazie i funkcjach."
    if akcja != "execute_sql":
        return None
    sql = str(ti.get("query") or "")
    if len(sql) > LIMIT_SQL:
        return f"Zapytanie SQL jest zbyt długie do sprawdzenia (ponad {LIMIT_SQL} znaków) – właściciel zatwierdza je sam."
    if not tylko_odczyt(sql):
        return ("Zapytanie SQL, które nie jest samym odczytem (SELECT), czyta sekrety (Vault, kolejka pg_net) albo jest niejasne "
                "(np. niezamknięty tekst) – właściciel zatwierdza każdą zmianę w bazie (także test cofany na końcu) i każdy odczyt sekretów.")
    return None


# ---------- wspólne ----------


def decyzja(data: dict, root: str) -> dict | None:
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input") or {}
    if tool in ("Bash", "PowerShell"):
        powod = decyzja_powloki(str(ti.get("command") or ""), root, data.get("cwd"))
    elif tool.startswith("mcp__"):
        powod = decyzja_mcp(tool, ti)
    else:
        powod = decyzja_pliku(ti, root)
    if not powod:
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": powod,
    }}


class WejscieNieczytelne(ValueError):
    """Nie wiadomo, jakie narzędzie i z czym jest wywoływane – hook pyta właściciela."""


def wczytaj(surowe: bytes) -> dict:
    """Dane od Claude Code: obiekt JSON (UTF-8) z nazwą narzędzia i jego parametrami; inaczej WejscieNieczytelne."""
    try:
        data = json.loads(surowe.decode("utf-8"))
    except (ValueError, RecursionError) as e:      # zły JSON, puste wejście, złe UTF-8, zbyt głębokie zagnieżdżenie
        raise WejscieNieczytelne("to nie jest poprawny JSON") from e
    if not isinstance(data, dict):
        raise WejscieNieczytelne("to nie jest obiekt JSON")
    tool, ti = data.get("tool_name"), data.get("tool_input")
    if not isinstance(tool, str) or not tool or not isinstance(ti, dict):
        raise WejscieNieczytelne("brak nazwy narzędzia albo jego parametrów")
    if tool in ("Bash", "PowerShell"):
        wartosc = ti.get("command")
    elif tool.startswith("mcp__"):
        return data                                # parametry zależą od akcji; execute_sql bez zapytania i tak pyta
    else:
        wartosc = ti.get("file_path") or ti.get("notebook_path")
    if not isinstance(wartosc, str) or not wartosc:
        raise WejscieNieczytelne("brak polecenia albo ścieżki pliku")
    return data


def main() -> int:
    try:
        data = wczytaj(sys.stdin.buffer.read())
        out = decyzja(data, os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd())
    except WejscieNieczytelne as e:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                      "permissionDecisionReason": f"Hook plików krytycznych: nieczytelne dane na wejściu ({e})."}}
    except Exception as e:            # noqa: BLE001 – błąd analizy = pytanie, nie cicha zgoda
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                      "permissionDecisionReason": f"Hook plików krytycznych: błąd analizy ({type(e).__name__})."}}
    if out:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
