"""Where a program is that the kit starts: uv, git."""

from __future__ import annotations

import os
import shutil


def find_program(name: str) -> str | None:
    """Program ``name`` in PATH's own folders. ``shutil.which`` alone looks in the current folder
    first on Windows, and a folder from elsewhere may hold a ``uv.exe``."""
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if os.path.isabs(folder) and (found := shutil.which(os.path.join(folder, name))):
            return found
    return None
