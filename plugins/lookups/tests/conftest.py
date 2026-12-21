"""The lookups plugin's fixtures: an inline session in tenant t (`s`), one in personal beside
it (`personal`), a real one whose runtimes make nothing (`main`), and what the tests share to
check a result."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import toft_lookups
from toft.contracts import ExecutionResult, Status
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session, TenantCommands
from toft.testing import MemorySecrets, inline_session
from toft.vault.configs import VaultConfig

CURRENCY = {"704": "VND", "840": "USD"}  # the README's example


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_lookups.MODULE,)) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal", modules=(toft_lookups.MODULE,)) as session:
        yield session


@pytest.fixture
def main() -> Iterator[Session]:
    """A real session in tenant t, as a notebook opens one: its runtimes are the real ones,
    set to make and install nothing, so a call that needs a runtime fails instead of
    starting one. A call that passes ran in main."""
    tenant_command("tenant.create", name="t")
    configs = {
        "vault": VaultConfig(secret_store=MemorySecrets()),  # never the keychain
        "runtimes": RuntimesConfig(auto_create=False, auto_install=False),
    }
    with Session("t", configs=configs) as session:
        yield session


def tenant_command(operation: str, **params) -> ExecutionResult:
    """A tenant command (`tenant.create`, `tenant.archive`), as `toft tenant ...` runs it."""
    with TenantCommands() as tenants:
        return ok(tenants.dispatch(operation, **params))


def ok(result: ExecutionResult) -> ExecutionResult:
    assert result.status is Status.SUCCESS, result.errors
    return result


def refused(result: ExecutionResult, code: str) -> ExecutionResult:
    """`result` failed with `code` as its only error."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    return result


def put(s, name: str, data, **params) -> ExecutionResult:
    return ok(s.dispatch("lookups.set", name=name, data=data, **params))
