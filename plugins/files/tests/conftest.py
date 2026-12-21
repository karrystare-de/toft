"""The files plugin's fixture: an inline session with one folder scope, `raw`, and `cli`,
which runs `toft ...` against it."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

import toft_files
from toft import modules
from toft.cli import main
from toft.core.config import ModuleConfig
from toft.dispatch import HandlerContext, ModuleSpec
from toft.dispatch._inline import InlineExecutor
from toft.session import Session
from toft.testing import EXECUTOR_MODULE, InlineExplain, inline_session, without_runtimes

from .files_helpers import ok


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_files.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="raw"))
        yield session


def _inline_executor(context: HandlerContext) -> InlineExecutor:
    return InlineExecutor(context)


# the runtimes module's stand-in for the CLI's own session: calls run inline, as in `s`
RUNTIMES = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (InlineExplain,), executor=_inline_executor)


@pytest.fixture
def cli(s, monkeypatch, capsys) -> Callable[..., tuple[int, str, str]]:
    """`toft ...` in the session's tenant, its runtime calls run inline:
    `cli("files", "fetch-all", ...)` returns (exit code, stdout, stderr)."""
    listed = (*without_runtimes(modules.MODULES), RUNTIMES)
    monkeypatch.setattr(modules, "MODULES", listed, raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        code = main(["--tenant", "t", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return run
