"""Whether a person is at a terminal: what the CLI asks in, and what an operation asks itself
(`interactive`, `ask`: storage before a large copy in, runs before a re-run that deletes
something). Off a terminal (a pipe, a file, `< NUL`, CI, a notebook) nothing is asked. And
how a secret of one line or many is read there (`hidden_lines`)."""

from __future__ import annotations

import getpass
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TextIO


def is_terminal(stream: TextIO) -> bool:
    """Whether `stream` is a terminal a person types at. On Windows `isatty()` is true for
    any character device, the null device (`< NUL`) too, so the handle must also be a
    console's. A stream with no handle (a stand-in, as in tests) is taken at its word."""
    if not stream.isatty():
        return False
    if sys.platform != "win32":
        return True
    try:
        fd = stream.fileno()
    except (OSError, ValueError):  # io.UnsupportedOperation is both
        return True
    return _is_console(fd)


_elsewhere: ContextVar[bool] = ContextVar("elsewhere", default=False)


@contextmanager
def unattended() -> Iterator[None]:
    """In this block (and thread) nobody is asked in the terminal: the calls it makes are for a
    person somewhere else, as the console's are for its page."""
    token = _elsewhere.set(True)
    try:
        yield
    finally:
        _elsewhere.reset(token)


def interactive() -> bool:
    """Whether a person is at a terminal to answer: stdin and stderr both are one
    (`is_terminal`: on Windows a console, never `< NUL`). A script, CI or a notebook is
    never asked, so it never hangs; nor is a call made for somebody else (`unattended`)."""
    return not _elsewhere.get() and is_terminal(sys.stdin) and is_terminal(sys.stderr)


def ask(question: str) -> str:
    """Ask on stderr, read the answer from stdin: stdout stays the result's."""
    print(question, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline()


@contextmanager
def hidden_lines() -> Iterator[Callable[[str], str]]:
    """What reads a line typed in the terminal (`read("password: ")`), shown nowhere, as often
    as the block asks: a paste is many lines. On Linux and macOS getpass throws away what was
    pasted after the line it read, so the terminal shows nothing for the whole block instead;
    what is left unread after it is thrown away, and never reaches the shell. Windows'
    getpass keeps the next line."""
    try:
        import termios
    except ImportError:  # Windows
        yield getpass.getpass
        return
    try:
        fd = sys.stdin.fileno()
        before = termios.tcgetattr(fd)
    except (OSError, ValueError, termios.error):  # a stand-in for the terminal
        yield getpass.getpass
        return

    def read(label: str) -> str:
        print(label, end="", file=sys.stderr, flush=True)
        line = sys.stdin.readline()
        print(file=sys.stderr)
        if not line:
            raise EOFError
        return line.rstrip("\n")

    hidden = [*before]
    hidden[3] &= ~termios.ECHO
    termios.tcsetattr(fd, termios.TCSAFLUSH, hidden)
    try:
        yield read
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, before)


def _is_console(fd: int) -> bool:
    """Whether file descriptor `fd` is a Windows console: only a console has a mode."""
    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError:
        return False
    mode = ctypes.c_uint32()
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
