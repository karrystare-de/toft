"""The files plugin's fixture: an inline session with one folder scope, `raw`, and `cli`,
which runs `toft ...` against it."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterator

import pytest

import toft_files
from toft.session import Session
from toft.testing import inline_session

from .files_helpers import ok


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_files.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="raw"))
        yield session


@pytest.fixture
def cli(s, monkeypatch, capsys) -> Callable[..., tuple[int, str, str]]:
    """`toft ...` against the session's tenant, run through an inline executor:
    `cli("files", "fetch-all", ...)` returns (exit code, stdout, stderr)."""
    monkeypatch.setattr(
        importlib.import_module("toft.cli.main"),
        "session",
        lambda tenant=None, environment=None: inline_session(
            tenant or "t", modules=(toft_files.MODULE,)
        ),
    )

    def run(*argv: str) -> tuple[int, str, str]:
        from toft.cli import main

        code = main(["--tenant", "t", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return run
