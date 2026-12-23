"""Which file a program's name stands for. Not `shutil.which`, which on Windows looks in main's
own current folder first: a folder from elsewhere may hold a `git.exe` or a `code.cmd`."""

from __future__ import annotations

import os
import re
from pathlib import PureWindowsPath

UNFILLED = re.compile(r"%[^%]+%")  # a variable nothing filled in: `%TOOLS%`


def find_on_path(name: str, path: str) -> str | None:
    """Program `name` in the folders of `path` (a PATH value) alone. An entry that is no
    folder of its own is skipped: a relative one (`bin`, `.`: main's current folder), one
    holding a variable nothing filled in (`%TOOLS%`), and on Windows one without a drive
    (`\\tools`, on the current drive)."""
    for folder in path.split(os.pathsep):
        if not os.path.isabs(folder) or UNFILLED.search(folder):
            continue
        if os.name == "nt" and not PureWindowsPath(folder).drive:
            continue
        found = find_in(folder, name)
        if found is not None:
            return found
    return None


def find_in(folder: str, name: str) -> str | None:
    """Program `name` in `folder`, on Windows with the extensions `PATHEXT` names."""
    endings = [""]
    if os.name == "nt":
        known = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        if not any(name.lower().endswith(e.lower()) for e in known):
            endings = known
    for ending in endings:
        candidate = os.path.join(folder, name + ending)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None
