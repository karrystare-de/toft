"""The files plugin's fixtures: an inline session with one folder scope, `raw`, a second one,
`work`, and `cli`, which runs `toft ...` against it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import toft_files
from toft import modules
from toft.cli import main
from toft.session import Session
from toft.storage.handlers import TempCreate
from toft.testing import INLINE_RUNTIMES, fill_disk, inline_session, without_runtimes

from .files_helpers import folder, ok


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_files.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="raw"))
        yield session


@pytest.fixture
def work(s) -> Path:
    """The folder of a second scope, `work`, for what a test writes."""
    ok(s.dispatch("storage.create", scope="work"))
    return folder(s, "work")


@pytest.fixture
def cli(s, monkeypatch, capsys) -> Callable[..., tuple[int, str, str]]:
    """`toft ...` in the session's tenant, its runtime calls run inline:
    `cli("files", "fetch-all", ...)` returns (exit code, stdout, stderr)."""
    listed = (*without_runtimes(modules.MODULES), INLINE_RUNTIMES)
    monkeypatch.setattr(modules, "MODULES", listed, raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        code = main(["--tenant", "t", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return run


@pytest.fixture
def full_disk(monkeypatch) -> Callable[[], None]:
    """Once called, every write to a file toft opened to write fails (`fill_disk`)."""
    return lambda: fill_disk(monkeypatch)


@pytest.fixture
def temps_made(monkeypatch) -> list[str]:
    """The purpose of each temp scope made from here on (run history keeps none of them)."""
    made: list[str] = []
    real = TempCreate.on_handle

    def on_handle(self, request):
        made.append(request.params.purpose)
        return real(self, request)

    monkeypatch.setattr(TempCreate, "on_handle", on_handle)
    return made
