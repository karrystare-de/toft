"""The parcel plugin's fixtures: two computers of one owner, each a TOFT_HOME of its own (`work`,
`home`), a clock that stands still, a folder to write parcels to, and the things that the tests put
into one."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import toft_parcel
from toft.contracts import ExecutionResult
from toft.session import Session
from toft.testing import (
    StillClock,
    TenantCli,
    clock_at,
    inline_session,
    make_tenants,
    ok,
    tenant_cli,
)

MODULES = (toft_parcel.MODULE,)
PASSWORD = "correct horse battery"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 40


@pytest.fixture(autouse=True)
def clock() -> Iterator[StillClock]:
    with clock_at(StillClock(datetime(2026, 12, 21, 9, 0).astimezone())) as clock:
        yield clock


@dataclass(frozen=True)
class Computer:
    """A toft of its own: its TOFT_HOME, and a session in one of its levels."""

    home: Path
    monkeypatch: pytest.MonkeyPatch

    @contextmanager
    def level(self, name: str = "crm") -> Iterator[Session]:
        self.monkeypatch.setenv("TOFT_HOME", str(self.home))
        if not self.home.is_dir():
            make_tenants("crm")
        with inline_session(name, modules=MODULES) as session:
            yield session


@pytest.fixture
def work(tmp_path, monkeypatch) -> Computer:
    return Computer(tmp_path / "work", monkeypatch)


@pytest.fixture
def home(tmp_path, monkeypatch) -> Computer:
    return Computer(tmp_path / "home", monkeypatch)


@pytest.fixture
def s(work) -> Iterator[Session]:
    with work.level() as session:
        yield session


@pytest.fixture
def out(tmp_path) -> Path:
    """Where parcels go."""
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    return tenant_cli(capsys, monkeypatch, *MODULES)


def note(s: Session, title: str, text: str = "x", **more: Any) -> str:
    return str(ok(s.dispatch("docs.new", title=title, text=text, **more)).report["id"])


def file(s: Session, name: str, data: bytes = PNG) -> str:
    """A library file, whose title is its name."""
    added = s.dispatch("docs.library_put", value=data, name=name)
    return str(ok(added).report["id"])


def export(s: Session, out: Path, *things: str, **more: Any) -> Path:
    """The parcel of these things for me, with the tests' password."""
    given = {"things": list(things), "for_whom": "me", "password": PASSWORD, "to": str(out)} | more
    return Path(ok(s.dispatch("parcel.export", **given)).report["file"])


def take(s: Session, path: Path, **more: Any) -> ExecutionResult:
    """Take it in, with the tests' password when it is one of those that have it."""
    password = PASSWORD if path.suffix == ".toft" else None
    return s.dispatch("parcel.take", **({"file": str(path), "password": password} | more))


def warned(result: ExecutionResult) -> list[str]:
    return [one.code for one in ok(result).warnings]


def parcel_of(out: Path, data: bytes, name: str = "by-hand.toft.zip") -> Path:
    """A parcel that no toft wrote."""
    path = out / name
    path.write_bytes(data)
    return path
