"""Which file a program's name stands for, a script of toft's own started as a program
(`start_script`), and how what a program prints is read (`AS_SAID`). A name is never looked up
with `shutil.which`: on Windows that looks in main's own current folder first, and a folder from
elsewhere may hold a `git.exe` or a `code.cmd`."""

from __future__ import annotations

import codecs
import locale
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any

from toft.core.paths import WIN_ACCESS_DENIED
from toft.core.processes import CREATE_BREAKAWAY_FROM_JOB

AS_SAID = "toft.as_said"  # how to decode what a program prints as UTF-8 (`errors=`): `_as_said`
UNFILLED = re.compile(r"%[^%]+%")  # a variable nothing filled in: `%TOOLS%`


def _as_said(error: UnicodeError) -> tuple[str, int]:
    """What is no UTF-8 as the encoding of the system has it: a program that is no Python writes a
    pipe in Windows' own. A letter that is lost is a mark, and a secret with it is no longer known
    for one. Elsewhere that encoding is UTF-8 too, and it is the mark."""
    if not isinstance(error, UnicodeDecodeError):
        raise error
    odd = error.object[error.start : error.end]
    return odd.decode(locale.getencoding(), "replace"), error.end


codecs.register_error(AS_SAID, _as_said)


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


@dataclass(frozen=True)
class Started:
    """A script that runs. `ends_with_main`: the Windows job object that this process runs in (a
    launcher's, an IDE's) lets none out, so what closes that ends the script too."""

    process: subprocess.Popen[bytes]
    ends_with_main: bool = False


def start_script(script: str, *args: str) -> Started:
    """Start `script`, a file of toft's own that needs the standard library alone, as a
    program that goes on when this process ends: closing the terminal, Ctrl-C and the end of a
    job object this one runs in don't reach it, but for one that lets no process out
    (`Started.ends_with_main`). It is talked to over its stdin and stdout, never by arguments,
    which every program can read; what it writes to stderr is dropped. It takes nothing from the
    folder it is started in, nor from PYTHONPATH."""
    argv = [sys.executable, "-I", "-S", script, *args]
    options: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "cwd": os.path.dirname(sys.executable),
    }
    if sys.platform != "win32":
        return Started(subprocess.Popen(argv, start_new_session=True, **options))
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    try:
        away = flags | CREATE_BREAKAWAY_FROM_JOB
        return Started(subprocess.Popen(argv, creationflags=away, **options))
    except PermissionError as exc:
        if exc.winerror != WIN_ACCESS_DENIED:
            raise
        return Started(subprocess.Popen(argv, creationflags=flags, **options), ends_with_main=True)
