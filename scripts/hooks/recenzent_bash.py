#!/usr/bin/env python3
"""Hook subagenta „recenzent” (PreToolUse, Bash/PowerShell): tylko polecenia do odczytu i testy.

Przepuszcza wyłącznie: git diff / log / show / status / merge-base / rev-parse / branch --show-current,
node --test, node --check, python -m unittest oraz cd. Wszystko inne – blokada (kod 2).
"""
from __future__ import annotations

import json
import re
import sys

DOZWOLONE = re.compile(
    r"^(?:cd\s+\S.*"
    r"|git\s+(?:--no-pager\s+)?(?:diff|log|show|status|merge-base|rev-parse)\b.*"
    r"|git\s+branch\s+--show-current\s*"
    r"|(?:TZ=\S+\s+)?node\s+--(?:test|check)\b.*"
    r"|python3?\s+-m\s+unittest\b.*)$",
    re.S,
)
ZABRONIONE = re.compile(r"[>`]|\$\(|--output\b|--ext-diff")
SEP = re.compile(r"&&|;|\|\||\n|\|")


def dozwolone(command: str) -> bool:
    if ZABRONIONE.search(command):
        return False
    parts = [p.strip() for p in SEP.split(command) if p.strip()]
    # potok tylko do head/tail/grep (skracanie wyniku)
    ok_pipe = re.compile(r"^(?:head|tail|grep)\b[^|]*$")
    return bool(parts) and all(DOZWOLONE.match(p) or ok_pipe.match(p) for p in parts)


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return 0
    command = str((data.get("tool_input") or {}).get("command") or "")
    if dozwolone(command):
        return 0
    sys.stderr.reconfigure(encoding="utf-8")
    sys.stderr.write("Recenzent: dozwolone tylko git diff/log/show/status i uruchamianie testów (tylko odczyt).\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
