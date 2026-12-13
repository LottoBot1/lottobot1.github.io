#!/usr/bin/env python3
"""Hook Claude Code (PreToolUse, Edit|Write|MultiEdit|NotebookEdit): pliki krytyczne Typer49.

Dla plików bazy, polityki prywatności, Digital Asset Links, automatów GitHuba, CNAME, manifestu
i przyszłych plików płatności zwraca decyzję „ask” – właściciel zatwierdza każdą edycję.
Pozostałe pliki: brak decyzji (zwykłe uprawnienia). Tylko biblioteka standardowa.
Nowy plik krytyczny = nowa reguła w KRYTYCZNE.
"""
from __future__ import annotations

import json
import os
import re
import sys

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


def wzgledna(path: str, root: str) -> str | None:
    """Ścieżka względem projektu z „/”, albo None, gdy plik jest poza projektem."""
    if not path:
        return None
    full = os.path.normcase(os.path.abspath(os.path.join(root, path)))
    base = os.path.normcase(os.path.abspath(root))
    try:
        rel = os.path.relpath(full, base)
    except ValueError:                 # inny dysk w Windows
        return None
    if rel == os.curdir or rel.startswith(os.pardir):
        return None
    # normcase zmienia wielkość liter w Windows – odtwórz oryginalną końcówkę ścieżki
    orig = os.path.abspath(os.path.join(root, path))
    return orig[len(orig) - len(rel):].replace("\\", "/")


def opis(rel: str) -> str | None:
    for rx, what in KRYTYCZNE:
        if rx.search(rel):
            return what
    return None


def decyzja(data: dict, root: str) -> dict | None:
    ti = data.get("tool_input") or {}
    rel = wzgledna(str(ti.get("file_path") or ti.get("notebook_path") or ""), root)
    what = opis(rel) if rel else None
    if not what:
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": f"Plik krytyczny ({what}): {rel} – właściciel zatwierdza każdą edycję.",
    }}


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return 0
    root = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()
    out = decyzja(data, root)
    if out:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
