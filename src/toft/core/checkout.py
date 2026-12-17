"""The source checkout main runs from (the design, "Where toft comes from"), and its uv lock.
The notebook module's doctor holds main's packages to that lock; a module may read neither
file itself."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

PYPROJECT = "pyproject.toml"
LOCK = "uv.lock"
NAME = "toft"  # the root package of the workspace


def checkout(start: Path | None = None) -> Path | None:
    """The source checkout main runs from (`src/toft/core/checkout.py` lies in it), or None
    when main is not installed from one."""
    here = (start or Path(__file__)).resolve()
    root = here.parents[3] if len(here.parents) > 3 else here.parent
    try:
        name = tomllib.loads((root / PYPROJECT).read_text(encoding="utf-8"))["project"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return root if name == NAME and (root / LOCK).is_file() else None


def lock(root: Path | None = None) -> dict[str, Any] | None:
    """The checkout's `uv.lock`, as TOML; None when main runs from no checkout."""
    found = root or checkout()
    if found is None:
        return None
    return tomllib.loads((found / LOCK).read_text(encoding="utf-8"))
