"""What the core tests share: tenants seeded straight into the tenant list, a file that another
program holds open, how quick one thing is beside another, and stand-ins for the DuckDB pieces
`toft.core.sql` and `toft.core.rules` meet (core imports no driver)."""

from __future__ import annotations

import contextlib
import math
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import TenantCatalog, TenantContext, toft_home


def _seed(*names: str, archived: Sequence[str] = ()) -> Path:
    home = toft_home()
    with TenantCatalog.at(home) as catalog:
        for name in names:
            for folder in TenantContext.at(home, name).folders.values():
                folder.mkdir(parents=True, exist_ok=True)
            catalog.add(name, None)
            if name in archived:
                catalog.set_archived(name, True)
    return home


@pytest.fixture
def seed() -> Callable[..., Path]:
    """`seed("personal", "acme", archived=("acme",))`: tenants in TOFT_HOME's tenant list,
    with their folders, as `tenant.create` leaves them, without the tenants module. Gives
    TOFT_HOME."""
    return _seed


@contextlib.contextmanager
def held_by_another(path: Path, access: int, share: int) -> Iterator[Callable[[], None]]:
    """`path` as another process holds it that opened it so (Windows), until what this gives is
    called, or the block ends."""
    import _winapi

    handle = _winapi.CreateFile(str(path), access, share, 0, _winapi.OPEN_EXISTING, 0, 0)
    let_go = threading.Lock()

    def close() -> None:
        if let_go.acquire(blocking=False):
            _winapi.CloseHandle(handle)

    try:
        yield close
    finally:
        close()


def is_quicker(
    work: Callable[[], object], times: float, other: Callable[[], object], *, spare_s: float = 0.0
) -> bool:
    """Whether `work` takes less than `times` the time of `other`, and `spare_s` more.

    By what this thread itself works: a clock on the wall also counts the time it waits for a
    processor that other tests have. The two take turns, and the best of each counts, as a slow
    moment of the computer, or a round of Python's garbage collector, can fall into one of them. It
    takes three of those to call a quick one slow; a slow one is slow each time. The clock moves in
    steps, 16 ms on Windows."""

    def worked_s(what: Callable[[], object]) -> float:
        began = time.thread_time()
        what()
        return time.thread_time() - began

    best = its_best = math.inf
    for _ in range(3):
        best, its_best = min(best, worked_s(work)), min(its_best, worked_s(other))
        if best < times * its_best + spare_s:
            return True
    return False


DELETE, READ = 0x00010000, 0x80000000  # what a file is opened for
SHARE_READ, SHARE_ALL = 1, 1 | 2 | 4


# -- DuckDB stand-ins ------------------------------------------------------------------------


@dataclass(frozen=True)
class FakeType:
    name: str


@dataclass(frozen=True)
class FakeStatement:
    type: FakeType


def statements(*types: str) -> list[FakeStatement]:
    """What `extract_statements` gives for SQL holding statements of these types."""
    return [FakeStatement(FakeType(t)) for t in types]


class FakeCursor:
    def __init__(self, rows: Sequence[Sequence[Any]], names: Sequence[str]) -> None:
        self._rows = rows
        self.description = [(n, None) for n in names]

    def fetchall(self) -> Sequence[Sequence[Any]]:
        return self._rows

    def fetchone(self) -> Sequence[Any] | None:
        return self._rows[0] if self._rows else None


# named like DuckDB's own exceptions, which core never imports: it judges them by class name
class ParserException(Exception):
    pass


class BinderException(Exception):
    pass


class CatalogException(Exception):
    pass


class PermissionException(Exception):
    pass


class ConversionException(Exception):
    pass


class InvalidInputException(Exception):
    """What `error('...')` in a query raises, for one."""


class OutOfMemoryException(Exception):
    pass
