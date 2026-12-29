"""Which file a program's name stands for, a script of toft's own started as a program
(`start_script`), and how what a program prints is read (`Printed`). A name is never looked up
with `shutil.which`: on Windows that looks in main's own current folder first, and a folder from
elsewhere may hold a `git.exe` or a `code.cmd`."""

from __future__ import annotations

import codecs
import functools
import io
import locale
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import IO, Any

from toft.core.paths import WIN_ACCESS_DENIED
from toft.core.processes import CREATE_BREAKAWAY_FROM_JOB
from toft.core.redact import WESTERN, BytesScrubber

AS_SAID = "toft.as_said"  # how to decode what a program prints as UTF-8 (`errors=`): `_as_said`
UNFILLED = re.compile(r"%[^%]+%")  # a variable nothing filled in: `%TOOLS%`


def _as_said(error: UnicodeError) -> tuple[str, int]:
    """What is no UTF-8 as the encoding of the system has it: a program that is no Python writes a
    pipe in Windows' own. A letter that is lost is a mark, and a secret with it is no longer known
    for one. Elsewhere that encoding is UTF-8 too, and it is the mark."""
    if not isinstance(error, UnicodeDecodeError):
        raise error
    return _in_own_page(error.object[error.start : error.end]), error.end


@functools.lru_cache(maxsize=4096)  # a program that writes so does it in every other word
def _in_own_page(odd: bytes) -> str:
    return odd.decode(locale.getencoding(), "replace")


codecs.register_error(AS_SAID, _as_said)

UTF_8 = ("utf-8", "cp65001")
ASKS_EVERY_S = 1.0  # the console's page, which a script may change: it takes longer than a line
_CHUNK = 65536


def pages() -> tuple[str, ...]:
    """The pages that a program here may write besides UTF-8 and UTF-16: Windows' own (ANSI), the
    one of its consoles (OEM), that of this process's console now, which the programs it starts
    share, and `WESTERN`, which a `chcp` in a script picks, or a program of another system writes.
    In `ascii` each letter beyond it is a `?` (a program with no locale)."""
    own = [locale.getencoding()]
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        asked = (kernel32.GetACP(), kernel32.GetOEMCP(), kernel32.GetConsoleOutputCP())
        own = [f"cp{page}" for page in asked if page]
    return tuple(p for p in dict.fromkeys((*own, *WESTERN, "ascii")) if p.lower() not in UTF_8)


class Printed:
    """What a program prints, as text, without what it has of `secrets()` (read again for each
    piece): whatever page it wrote them in, and wherever one write ended and the next began. All
    else is read as UTF-8, and what is none as Windows has it (`AS_SAID`).

    **Whatever reads a program's output reads it with this.** A secret that is written in UTF-8, or
    that only looks like one, is for the `Scrubber` that has the text next."""

    def __init__(self, secrets: Callable[[], Iterable[str]]) -> None:
        self._secrets = secrets
        self._held = ""  # the end of what came, when it may be the beginning of a secret
        self._pages, self._asked = pages(), time.monotonic()
        self._decode = codecs.getincrementaldecoder("utf-8")(errors=AS_SAID).decode

    def feed(self, data: bytes) -> str:
        """Take what the program wrote; give back what is told of it by now."""
        given, self._held = self._scrubber().scrub(self._held + data.decode("latin-1"))
        return self._decode(given.encode("latin-1"))

    def finish(self) -> str:
        """Give back what is held; what comes next starts afresh."""
        rest, self._held = self._held, ""
        return self._decode(self._scrubber().scrub_all(rest).encode("latin-1"), final=True)

    def lines(self, stream: IO[bytes]) -> Iterator[str]:
        """The lines of `stream` until its end, each as soon as it is whole; every line's end
        (CR LF, and the CR of a program that counts on one line) is a line feed."""
        ends = io.IncrementalNewlineDecoder(None, translate=True)
        begun: list[str] = []  # of the line that has no end yet
        while data := stream.read1(_CHUNK):  # type: ignore[attr-defined]
            *whole, rest = ends.decode(self.feed(data)).split("\n")
            for line in whole:
                yield "".join((*begun, line, "\n"))
                begun.clear()
            begun.append(rest)
        *whole, rest = ends.decode(self.finish(), final=True).split("\n")
        for line in whole:
            yield "".join((*begun, line, "\n"))
            begun.clear()
        if last := "".join((*begun, rest)):
            yield last

    def _scrubber(self) -> BytesScrubber:
        if time.monotonic() - self._asked > ASKS_EVERY_S:
            self._pages, self._asked = pages(), time.monotonic()
        return _scrubber(frozenset(self._secrets()), self._pages)


@functools.lru_cache(maxsize=16)
def _scrubber(secrets: frozenset[str], written_in: tuple[str, ...]) -> BytesScrubber:
    return BytesScrubber(secrets, written_in)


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
