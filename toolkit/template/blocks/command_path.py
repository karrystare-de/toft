"""The command path block: the file extensions Windows tries when it looks a command up on
PATH. The utilities that search PATH as the shell does carry it (envaudit, whichall).

A carrier imports nothing more for it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

# --- command path block: begin (from template/blocks/command_path.py; do not edit) ---


def path_exts(environ: Mapping[str, str]) -> list[str]:
    """PATHEXT in lower case on Windows (.com, .exe, .bat, .cmd unless set); nothing elsewhere,
    where a command is found by its own name."""
    if os.name != "nt":
        return []
    raw = environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD"
    return [e.lower() for e in raw.split(";") if e]


# --- command path block: end ---
