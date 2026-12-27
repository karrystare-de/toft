"""What the core tests share: tenants seeded straight into the tenant list, a file that another
program holds open, and stand-ins for the DuckDB pieces `toft.core.sql` and `toft.core.rules` meet
(core imports no driver)."""

from __future__ import annotations

import contextlib
import math
import mmap
import sqlite3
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
def still_mapped(path: Path) -> Iterator[mmap.mmap]:
    """The -shm file of the catalog at `path` as a process that was killed a moment ago leaves it
    on Windows: its locks are gone, and its memory still maps the file, so nobody may empty it.
    SQLite 3.53 refuses to open the catalog then; an older one (3.49) opens it all the same."""
    with open(f"{path}-shm", "w+b") as shm:
        shm.truncate(32768)
        with mmap.mmap(shm.fileno(), 32768) as mapped:
            yield mapped


def refused_while_mapped(
    monkeypatch: pytest.MonkeyPatch, owner: Any, step: str, *, times: float = math.inf
) -> list[float]:
    """The first `times` that `owner`'s `step` is taken, SQLite refuses it as it does for a file
    that is mapped (`still_mapped`), on every system. When it did."""
    looks, real = [], getattr(owner, step)

    def refused(*args: Any) -> Any:
        if len(looks) == times:
            return real(*args)
        looks.append(time.monotonic())
        exc = sqlite3.OperationalError("disk I/O error")
        exc.sqlite_errorcode = sqlite3.SQLITE_IOERR_TRUNCATE
        exc.sqlite_errorname = "SQLITE_IOERR_TRUNCATE"
        raise exc

    monkeypatch.setattr(owner, step, refused)
    return looks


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
