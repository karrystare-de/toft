"""Engines: the only code that imports the dataset plugin's drivers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import NamedTuple

from toft.core.errors import ErrorCategory, HandlerError

# how main and a runtime get a driver main runs as well (deltalake, duckdb: ADR 0004)
IN_MAIN_OR_A_RUNTIME = (
    "Main gets it with the `main` extra: uv sync --extra main (in a checkout: "
    "uv sync --all-packages --all-extras); a runtime with the `dataset` feature "
    "(toft runtimes install RUNTIME dataset)."
)


class Needed(NamedTuple):
    """Why a driver is needed, for NOT_INSTALLED: what cannot run without it (`so`) and how
    to get it (`hint`)."""

    so: str
    hint: str


@contextmanager
def needs(driver: str, so: str, hint: str) -> Iterator[None]:
    """Run a driver's lazy import: NOT_INSTALLED, naming what can't run (`so`) and how to get
    it, when `driver` itself is missing. Something the driver imports in turn is a real error:
    it passes through."""
    try:
        yield
    except ModuleNotFoundError as exc:
        if exc.name != driver:
            raise
        raise HandlerError(
            ErrorCategory.UNSUPPORTED, "NOT_INSTALLED", f"{driver} is not installed, so {so}", hint
        ) from None
