"""The mail plugin's fixtures: an inline session (every runtime call runs in this process), a
fake Exchange Online behind a fake transport, and profiles on it. Nothing here touches a network,
a mail server or a driver; `exchange`, for integration tests alone, runs an Exchange server on
127.0.0.1 and reaches it with exchangelib."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import toft_mail
from toft.session import Session
from toft.testing import (
    TenantCli,
    add_profile,
    inline_session,
    ok,
    server_certificate,
    tenant_cli,
)

from .graph_server import TENANT, GraphServer
from .world import MAILBOX

SECRET = "Zx8~client+secret/7f3a=="  # a profile's secret: no output may hold it
OWA = {"mailbox": MAILBOX, "tenant_id": TENANT, "client_id": "app-1"}


@pytest.fixture
def server(monkeypatch) -> GraphServer:
    """The server every job on owa reaches."""
    fake = GraphServer(SECRET)
    monkeypatch.setattr("toft_mail.engines.open_transport", lambda: fake)
    return fake


@pytest.fixture
def s(server) -> Iterator[Session]:
    with inline_session(modules=(toft_mail.MODULE,)) as session:
        yield session


@pytest.fixture
def ann(s) -> str:
    """Profile ann: ann@example.com in Exchange Online, signed in to by an app."""
    return add_owa(s, "ann")


@pytest.fixture
def raw(s) -> str:
    """An internal scope to download into."""
    ok(s.dispatch("storage.create", scope="raw", classification="internal"))
    return "raw"


@pytest.fixture
def cli(server, capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, toft_mail.MODULE)


@pytest.fixture
def exchange(tmp_path, monkeypatch) -> Iterator[Any]:
    """An Exchange server of the organisation's own, with ann as its one user; and
    `exchange.add_profile(session, name)`, a profile on it."""
    pytest.importorskip("exchangelib")
    from .ews_server import DOMAIN, USER, exchange_server

    users = tmp_path / "users.txt"
    users.write_text(f"{DOMAIN}:{USER}:{SECRET}\n", encoding="utf-8")
    monkeypatch.setenv("NTLM_USER_FILE", str(users))
    trusted, context = server_certificate(tmp_path, "exchange", "127.0.0.1")
    monkeypatch.setenv("SSL_CERT_FILE", str(trusted))
    with exchange_server(context) as running:

        def add(s: Session, name: str, *, secret: str | None = SECRET, **settings: Any) -> str:
            given = {"mailbox": MAILBOX, "server": f"127.0.0.1:{running.port}",
                     "user": f"{DOMAIN}\\{USER}", **settings}  # fmt: skip
            return _add(s, name, "ews", secret, given)

        running.add_profile = add  # type: ignore[attr-defined]
        monkeypatch.setattr("toft_mail.engines.clock", lambda: running.now)
        yield running


def add_owa(s: Session, name: str, *, secret: str | None = SECRET, **settings: Any) -> str:
    """A profile on owa with OWA's settings, each replaced by one given (None: left out)."""
    return _add(s, name, "owa", secret, {**OWA, **settings})


def _add(s: Session, name: str, platform: str, secret: str | None, given: dict[str, Any]) -> str:
    connector = given.pop("connector", None)
    more = {} if connector is None else {"connector": connector}
    settings = {k: v for k, v in given.items() if v is not None}
    add_profile(s, name, platform, secret=secret, settings=settings, **more)
    return name
