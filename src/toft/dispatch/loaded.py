"""toft's code as this process has it, beside what is on disk by now: an update of toft changes the
files of a job, a kernel or a console that runs, and what they import after that is new code that
meets their old one.

- `load_ahead(names)` imports what a job's call will need before that begins (`ModuleSpec.loads`).
- `is_newer_on_disk()` says whether toft's code was changed since this process loaded it, and
  `updated(exc, what)` gives the error for what went wrong over that."""

from __future__ import annotations

import importlib
import sys
import time
from collections.abc import Iterable
from pathlib import Path

from toft.contracts import ErrorCategory
from toft.core.errors import HandlerError

# as files have it; each entry point imports this package among the first of toft's
BEGAN = time.time()  # noqa: TID251


def load_ahead(names: Iterable[str]) -> None:
    """Import the modules `names`. One that fails is left: a runtime has only what its calls need,
    and a call that does need it says what is wrong as it gets there."""
    for name in names:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: S112  # the call that needs it says why
            continue


def is_newer_on_disk() -> bool:
    """Whether a file of toft's code, or of a plugin's, that this process loaded was changed (or
    taken away) since it began. A plugin is a package: a module of one file may have such a name too
    and is the owner's, as a kit is, which the toolkit loads as `toft_kit_NAME`."""
    for name, module in list(sys.modules.items()):
        file, top = getattr(module, "__file__", None), name.partition(".")[0]
        if file is None or not (top == "toft" or top.startswith("toft_")):
            continue
        if not hasattr(sys.modules.get(top), "__path__"):
            continue
        try:
            if Path(file).stat().st_mtime > BEGAN:
                return True
        except OSError:
            return True
    return False


def updated(exc: BaseException | None, what: str) -> HandlerError | None:
    """TOFT_UPDATED for `exc`, an error that nobody expected of `what`, when toft was updated while
    this process ran: its old code met new code, which is no bug. None when toft's code on disk is
    the one that was loaded."""
    if not is_newer_on_disk():
        return None
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TOFT_UPDATED",
        f"{type(exc).__name__} in {what}: toft was updated while this ran, and its code on disk is "
        "newer than the code that runs",
        "Start what was open over the update again (a notebook's kernel, the console, the capture "
        "window), then try again. An error that comes back then is a bug: report it.",
    )
