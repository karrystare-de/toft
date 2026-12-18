"""The source checkout main runs from (the design, "Where toft comes from"), its uv lock, and
how a runtime's features are named. The notebook module's doctor holds main's packages to that
lock; storage builds runtimes from the checkout, and the runtimes module reads its plugin
catalog from it. A module may read neither file itself, nor import another module: both use
these."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError

PYPROJECT = "pyproject.toml"
LOCK = "uv.lock"
NAME = "toft"  # the root package of the workspace
# a plugin's name, with its extras in brackets: echo, db[oracle], db[oracle,postgres]
_EXTRA = r"[a-z0-9][a-z0-9_-]*"
FEATURE = re.compile(rf"^([a-z][a-z0-9_-]*)(?:\[({_EXTRA}(?:,{_EXTRA})*)\])?$")
RUN = "run"  # the extra a plugin's base feature installs, always, when the plugin has one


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


def split_feature(text: str) -> tuple[str, frozenset[str]]:
    """`db[oracle,mssql]` -> ("db", {"oracle", "mssql"}), in lower case; `run` is implied, so
    it is left out. INVALID_PARAMS for what is no feature, never repeating it."""
    found = FEATURE.fullmatch(text.strip().lower())
    if found is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a feature is not a plugin's name with its extras",
            "A feature is a plugin's name, with its extras in brackets: echo, db[oracle].",
        )
    return found[1], frozenset(x for x in (found[2] or "").split(",") if x and x != RUN)


def feature_text(plugin: str, extras: Iterable[str]) -> str:
    """A feature as runtime.toml keeps it: `db[mssql,oracle]`, its extras sorted."""
    ordered = sorted(extras)
    return plugin + (f"[{','.join(ordered)}]" if ordered else "")
