"""What the notebook tests share: the tenants acme and beta (and personal), a Dispatcher on
acme with storage, artifacts and the notebook module, and `lab` and `code`, the stand-ins
for JupyterLab and VS Code on the fake machine every unit test has (tests/unit/conftest.py).

The JupyterLab stand-in starts no process and listens nowhere. A start reads the config file
toft wrote (its path is the one `--config=` word on the command line), and writes the
runtime file a real server writes, `jpserver-<pid>.json` with its token, into the runtime
folder the server was given (`JUPYTER_RUNTIME_DIR`). A stopped server no longer answers.
`ok(result)` gives a success's report; `err(result, code)` a failure's first error, which
must have a hint."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.notebook import MODULE as NOTEBOOK
from toft.storage import MODULE as STORAGE


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult, code: str):
    assert result.status is Status.FAILED, result.report
    assert result.errors[0].code == code, result.errors
    assert result.errors[0].hint
    return result.errors[0]


@pytest.fixture
def home(create) -> Path:
    """TOFT_HOME with the tenants acme and beta (and personal)."""
    return create("acme", "beta")


@pytest.fixture
def scope(home) -> Path:
    """Where acme's notebooks scope lives: files/notebooks."""
    return home / "tenants/acme/files/notebooks"


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    """A Dispatcher on acme, environment dev, with storage, artifacts and the notebook
    module."""
    with Dispatcher(TenantContext.at(home, "acme", "dev"), {}, NullRunStore()) as d:
        for spec in (STORAGE, ARTIFACTS, NOTEBOOK):
            d.register(spec)
        yield d


@pytest.fixture
def lab(notebook_machine):
    """The stand-in for JupyterLab's processes and HTTP API (tests/unit/conftest.py)."""
    return notebook_machine.jupyter


@pytest.fixture
def code(notebook_machine):
    """The stand-in for VS Code's `code` command (tests/unit/conftest.py)."""
    return notebook_machine.code
