"""The httpapi plugin's fixtures: an inline session (every runtime call runs in this process), a
fake server behind a fake transport, and profiles on it. Nothing here touches a network."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import toft_httpapi
from toft.session import Session
from toft.testing import TenantCli, add_profile, inline_session, tenant_cli

from .fakes import FakeServer

SECRET = "tok-7f3a+mark/er=="  # a profile's secret: no output may hold it, in any of its forms
BASE = "https://api.test/base"
# every way of logging in with a secret, each a profile's settings
LOGINS = {
    "bearer": {"login": "bearer"},
    "basic": {"login": "basic", "user": "ann"},
    "header": {"login": "api_key_header"},
    "oauth": {"login": "oauth_client", "client_id": "c", "login_url": "https://api.test/token"},
}


@pytest.fixture
def server(monkeypatch) -> FakeServer:
    """The server every job reaches."""
    fake = FakeServer()
    monkeypatch.setattr("toft_httpapi.engines.open_transport", lambda: fake)
    return fake


@pytest.fixture
def s(server) -> Iterator[Session]:
    with inline_session(modules=(toft_httpapi.MODULE,)) as session:
        yield session


@pytest.fixture
def crm(s) -> str:
    """Profile crm: https://api.test/base, a bearer token."""
    add_http(s, "crm", secret=SECRET, login="bearer")
    return "crm"


@pytest.fixture
def cli(server, capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, toft_httpapi.MODULE)


def add_http(s: Session, name: str, *, secret: str | None = None, **settings: Any) -> str:
    """A profile on http; its base_url is BASE unless given."""
    connector = settings.pop("connector", None)
    more = {} if connector is None else {"connector": connector}
    given = {"base_url": BASE, **settings}
    add_profile(s, name, "http", secret=secret, settings=given, **more)
    return name
