"""Which file a program's name stands for, and a script of toft's own started as a program
(`start_script`). A name is never looked up with `shutil.which`: on Windows that looks in main's
own current folder first, and a folder from elsewhere may hold a `git.exe` or a `code.cmd`."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import PureWindowsPath
from typing import Any

CREATE_BREAKAWAY_FROM_JOB = 0x01000000  # Windows: not in the job object this process runs in
_ACCESS_DENIED = 5  # what Windows says when that job object lets no process out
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


def start_script(script: str, *args: str) -> subprocess.Popen[bytes]:
    """Start `script`, a file of toft's own that needs the standard library alone, as a
    program that goes on when this process ends: closing the terminal, Ctrl-C and the end of a
    job object this one runs in (where that lets a process out) don't reach it. It is talked to
    over its stdin and stdout, never by arguments, which every program can read; what it writes to
    stderr is dropped. It takes nothing from the folder it is started in, nor from PYTHONPATH."""
    argv = [sys.executable, "-I", "-S", script, *args]
    options: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "cwd": os.path.dirname(sys.executable),
    }
    if sys.platform != "win32":
        return subprocess.Popen(argv, start_new_session=True, **options)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    try:
        away = flags | CREATE_BREAKAWAY_FROM_JOB
        return subprocess.Popen(argv, creationflags=away, **options)
    except PermissionError as exc:
        if exc.winerror != _ACCESS_DENIED:
            raise
        return subprocess.Popen(argv, creationflags=flags, **options)
