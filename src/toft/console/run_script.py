"""What `run.bat` and `run.sh` ask of toft: the folder they are run in is its home, never the
checkout, and a hint names a command as the owner types it there."""

from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path

from toft.core.checkout import checkout
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import is_within, resolved
from toft.core.tenant import toft_home

RUN_SCRIPT = "TOFT_RUN_SCRIPT"  # run.bat's or run.sh's own path, when it started toft


def refuse_script_in_checkout() -> None:
    """`refuse_checkout`, for any command that a run script runs."""
    if os.environ.get(RUN_SCRIPT):
        refuse_checkout(toft_home())


def toft_here() -> str:
    """What starts a toft command as the owner types it. A run script takes the folder it is run
    in as toft's home, and needs no `toft` on PATH: there a plain `toft` would work in another
    home, or not at all."""
    script = os.environ.get(RUN_SCRIPT)
    return f"{as_typed(script)} --" if script else "toft"


def as_typed(path: str) -> str:
    """`path` as a shell takes it to start a program. On Windows each folder that needs quotes
    has its own: cmd, PowerShell and Git Bash all read `D:\\"my toft"\\run.bat` as one path, and
    no quotes around the whole are good in all three."""
    if sys.platform != "win32":
        return shlex.quote(path)
    return re.sub(r"[^\\/]*[^\w\\/.:~+-][^\\/]*", lambda part: f'"{part[0]}"', path)


def refuse_checkout(home: Path) -> None:
    """The run scripts take the folder they are run in as toft's home: never the checkout,
    where what toft keeps would end in the repository."""
    root = checkout()
    if root is not None and is_within(resolved(home), root):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "HOME_IN_CHECKOUT",
            "toft's home would be in its own checkout",
            "Go to your work folder first, and start it from there: run.sh or run.bat by its "
            "whole path. TOFT_HOME names a home of its own.",
        )
