"""Write a file whole or not at all: stage it next to the target, then move it into place."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"
HELD_S = 2.0  # how long a move that Windows refuses is tried again
POLL_S = 0.01


def move_into_place(staged: Path | str, target: Path | str) -> None:
    """``os.replace``, for a file or a folder that was just written. A virus scanner reads each new
    file, and while it does Windows moves neither the file nor its folder: that is over in a moment,
    so it is tried again for ``HELD_S`` seconds."""
    until = time.monotonic() + HELD_S
    while True:
        try:
            return os.replace(staged, target)
        except PermissionError:
            if not WINDOWS or time.monotonic() >= until:
                raise
        time.sleep(POLL_S)


def write_text_atomic(path: Path, text: str) -> None:
    """Write ``text`` as UTF-8 with LF line ends (so a write on Windows leaves Git nothing to
    change). A failure leaves the old file as it was and no staged file behind."""
    path = Path(path)
    handle, staged = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        move_into_place(staged, path)
    except BaseException:
        Path(staged).unlink(missing_ok=True)
        raise
