"""The files plugin's fixture: an inline session with one folder scope, `raw`, and `cli`,
which runs `toft ...` against it."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

import toft_files
from toft import modules
from toft.cli import main
from toft.session import Session
from toft.testing import INLINE_RUNTIMES, inline_session, without_runtimes

from .files_helpers import ok


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_files.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="raw"))
        yield session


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
