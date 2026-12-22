"""Engines: the only code that imports the dataset plugin's drivers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from toft.core.errors import ErrorCategory, HandlerError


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
