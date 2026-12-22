"""The httpapi plugin's fixtures: an inline session (every runtime call runs in this process), a
fake server behind a fake transport, and profiles on it. Nothing here touches a network."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Iterator
from typing import Any

import pytest

import toft_httpapi
from toft.cli import main
from toft.contracts import ExecutionResult, Status
from toft.session import Session
from toft.testing import MemorySecrets, add_profile, inline_session
from toft.vault.configs import VaultConfig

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

type Run = Callable[..., tuple[int, str, str]]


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
def cli(server, capsys, monkeypatch) -> Run:
    """`cli(*argv, tty=False)` on tenant acme: the exit code, stdout and stderr. Every command
    runs in an inline session, and the sessions share one memory store for secrets."""
    assert main(["tenant", "create", "acme"]) == 0
    capsys.readouterr()
    store = MemorySecrets()
    runners = importlib.import_module("toft.cli.main")  # the module: the package's main is
    real = runners.runner_for  # the function

    def runner_for(needs_tenant, args):
        if not needs_tenant:
            return real(needs_tenant, args)
        return inline_session(
            args.tenant or "acme",
            modules=(toft_httpapi.MODULE,),
            environment=args.environment,
            vault=VaultConfig(secret_store=store),
        )

    monkeypatch.setattr(runners, "runner_for", runner_for)

    def call(*argv: str, tty: bool = False) -> tuple[int, str, str]:
        # set at each call: pytest swaps its own stdout in after the fixtures
        monkeypatch.setattr(sys.stdin, "isatty", lambda: tty)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
        code = main(list(argv) if argv[:1] == ("_complete",) else ["--tenant", "acme", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return call


def add_http(s: Session, name: str, *, secret: str | None = None, **settings: Any) -> str:
    """A profile on http; its base_url is BASE unless given."""
    connector = settings.pop("connector", None)
    more = {} if connector is None else {"connector": connector}
    given = {"base_url": BASE, **settings}
    add_profile(s, name, "http", secret=secret, settings=given, **more)
    return name


def ok(res: ExecutionResult) -> ExecutionResult:
    assert res.status is Status.SUCCESS, res.errors
    return res


def failed(res: ExecutionResult, code: str):
    assert res.status is Status.FAILED, res
    (error,) = res.errors
    assert error.code == code and error.hint, error
    return error
