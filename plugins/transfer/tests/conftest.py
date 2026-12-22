"""The transfer plugin's fixtures: an inline session (every runtime call runs in this process),
a fake SFTP server behind the plugin's own seam, and profiles on it. Nothing here touches a
network or a driver."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import toft_transfer
from toft.session import Session
from toft.testing import TenantCli, add_profile, inline_session, ok, tenant_cli

from .fakes import KEY, FakeServer

SECRET = "pw-7f3a+mark/er=="  # a profile's secret: no output may hold it
SETTINGS = {"host": "sftp.test", "user": "ann", "fingerprint": KEY.fingerprint}


@pytest.fixture
def server(monkeypatch) -> FakeServer:
    """The server every job reaches."""
    fake = FakeServer(password=SECRET)
    monkeypatch.setattr("toft_transfer.engines.open_ssh", lambda timeout_s: fake)
    return fake


@pytest.fixture
def s(server) -> Iterator[Session]:
    with inline_session(modules=(toft_transfer.MODULE,)) as session:
        yield session


@pytest.fixture
def bank(s) -> str:
    """Profile bank: ann at sftp.test, a password, its host key known."""
    add_sftp(s, "bank")
    return "bank"


@pytest.fixture
def out(s) -> str:
    """An internal scope to download into."""
    ok(s.dispatch("storage.create", scope="exports", classification="internal"))
    return "exports"


@pytest.fixture
def cli(server, capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, toft_transfer.MODULE)


def add_sftp(s: Session, name: str, *, secret: str | None = SECRET, **settings: Any) -> str:
    """A profile on sftp with SETTINGS, each replaced by one given (None: left out)."""
    connector = settings.pop("connector", None)
    more = {} if connector is None else {"connector": connector}
    given = {k: v for k, v in {**SETTINGS, **settings}.items() if v is not None}
    add_profile(s, name, "sftp", secret=secret, settings=given, **more)
    return name
