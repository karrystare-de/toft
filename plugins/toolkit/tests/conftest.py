"""The toolkit's fixtures: a checkout of made-up kits (`kits`), a session that has them
(`start`, called once they are made), and `cli`, which runs `toft ...` against it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from toft.session import Session
from toft.testing import TenantCli, inline_session, tenant_cli

from .toolkit_helpers import ok, with_kits


@pytest.fixture
def kits(tmp_path) -> Path:
    """An empty checkout: `make_kit(kits, NAME, SCRIPT)` adds one."""
    root = tmp_path / "checkout"
    root.mkdir()
    return root


@pytest.fixture
def start(kits) -> Iterator[Callable[[], Session]]:
    """Open the session, its toolkit the kits made so far, with the scopes `raw` and `work`."""
    opened: list[Session] = []

    def open_() -> Session:
        session = inline_session(specs=with_kits(kits))
        opened.append(session)
        for scope in ("raw", "work"):
            ok(session.dispatch("storage.create", scope=scope))
        return session

    yield open_
    for session in opened:
        session.close()


@pytest.fixture
def cli(monkeypatch, capsys) -> TenantCli:
    """`toft ...` in a new tenant, its jobs run inline: (exit code, stdout, stderr)."""
    return tenant_cli(capsys, monkeypatch)
