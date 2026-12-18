"""Whether a person is at a terminal: what the CLI asks in, and what storage asks before a
large copy in. Off a terminal (a pipe, a file, `< NUL`, CI, a notebook) nothing is asked."""

from __future__ import annotations

import sys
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
