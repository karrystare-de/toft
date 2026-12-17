"""The staged folder block: write a set of files into a new folder beside the target, then
swap it in, so a reader never sees half a set and a failed run leaves the old one. ddldump
and sqlrun carry it; kit_util's write_atomic does the same for one file.

A carrier imports contextlib, os, shutil, tempfile, Iterator (collections.abc) and Path for it.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

# --- staged folder block: begin (from template/blocks/staged_folder.py; do not edit) ---


@contextlib.contextmanager
def staged_folder(target: Path) -> Iterator[Path]:
    """A new folder beside ``target`` to write in: it takes ``target``'s place (an old one is
    removed) when the block ends, and is removed when the block fails."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".{target.name}-"))
    try:
        yield staging
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# --- staged folder block: end ---
