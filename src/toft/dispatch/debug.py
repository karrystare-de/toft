"""Where a bug happened, on stderr, when the owner asks for it.

A bug's error (UNEXPECTED_ERROR) names the exception's type only: its message can hold a
connection string or a bound value. With `TOFT_DEBUG=1` the Dispatcher also prints where it
happened (`print_where`): the call, then each frame's file, line and function, never the
message or a local. A worker starts with a clean set of variables, with no TOFT_* among
them, so main starts it with `--debug` instead (`toft.dispatch.channel.worker_argv`), and
the worker calls `debug_on()`.
"""

from __future__ import annotations

import os
import sys
import threading
import traceback

DEBUG_VARIABLE = "TOFT_DEBUG"
_DEBUG = threading.Event()  # set by `python -m toft.worker --debug`


def debugging() -> bool:
    """Whether a bug prints where it happened: TOFT_DEBUG=1, or a worker started with
    `--debug`."""
    return _DEBUG.is_set() or os.environ.get(DEBUG_VARIABLE) == "1"


def debug_on() -> None:
    """Print where bugs happen from now on, in this process (the worker's `--debug`)."""
    _DEBUG.set()


def where_it_happened(exc: BaseException, where: str) -> str:
    """`exc`'s type and `where` (the call), then the file, line and function of each frame
    it passed: never the exception's message or a local (they can hold a secret)."""
    lines = [f"toft: {type(exc).__name__} in {where}"]
    lines += [
        f"  {f.filename}:{f.lineno} in {f.name}" for f in traceback.extract_tb(exc.__traceback__)
    ]
    return "\n".join(lines)


def print_where(exc: BaseException, where: str) -> None:
    """When debugging, print where `exc` happened on stderr (`where_it_happened`)."""
    if debugging():
        print(where_it_happened(exc, where), file=sys.stderr, flush=True)
