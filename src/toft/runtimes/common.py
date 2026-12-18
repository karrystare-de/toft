"""What the runtimes module's operations share: the params every runtime operation takes, the
plugin catalog of main's checkout, and how a runtime is said to a person (a row's summary, a
failure's code, the command that finishes a change)."""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from toft.core.checkout import checkout
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.shell import word
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.runtimes.names import ARTIFACT_TYPE, usable
from toft.runtimes.plugins import Processors, plugin_catalog

RUNTIME_ARG = {"help": "The runtime's name.", "positional": True, "complete": ARTIFACT_TYPE}
FEATURES_HELP = "Features to install, e.g. db[oracle] dataset (see toft runtimes plugins)."


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata=RUNTIME_ARG)


def timestamp() -> str:
    """Now, as the catalog records it."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def toft_version() -> str:
    """The version of toft main runs, which a runtime it builds is recorded with."""
    try:
        return version("toft")
    except PackageNotFoundError:  # main always is an installed toft; a bare tree says so
        return "unknown"


def failure_code(exc: BaseException) -> str:
    """The code a runtime's row records for a change that failed with `exc`: the error's own
    code, the one its run records for a bug (UNEXPECTED_ERROR), or INTERRUPTED (Ctrl-C)."""
    if isinstance(exc, HandlerError):
        return exc.code
    return "UNEXPECTED_ERROR" if isinstance(exc, Exception) else "INTERRUPTED"


def not_found(cat: RuntimeCatalog, name: str) -> HandlerError:
    near = difflib.get_close_matches(name, cat.names(), n=1)
    make = f"toft runtimes create {name if usable(name) else 'NAME'}"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "RUNTIME_NOT_FOUND",
        f"no runtime is named {name!r}" if usable(name) else "no runtime has that name",
        (f"Did you mean {near[0]}? " if near else "")
        + f"Make it: {make}; see them all: toft runtimes list",
    )


def summary(row: RuntimeRow) -> dict[str, Any]:
    """What a change's report says about runtime `row`."""
    keep = ("name", "scope", "status", "features", "packages", "built_at", "expires_at")
    return {k: v for k, v in row.to_dict().items() if k in keep}


def install_command(name: str, features: Sequence[str], days: int | None = None) -> str:
    """The command that installs `features` into runtime `name`, as a shell parses it, with
    the expiry `days` when one is given."""
    words = ["toft runtimes install", name, *map(word, features)]
    return " ".join(words + ([f"--expires-after {days}"] if days is not None else []))


def plugins(*, internal: bool = True) -> Processors:
    """The checkout's processors; by default internal ones too: a runtime may install any of
    them. NOT_A_CHECKOUT when main runs from none."""
    root = checkout()
    if root is None:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_A_CHECKOUT",
            "toft does not run from a source checkout, which runtimes install toft and its "
            "plugins from",
            "Clone the repository, run uv sync --all-packages --all-extras in it, and start "
            "toft from that checkout: uv run toft.",
        )
    return plugin_catalog(root, internal=internal)
