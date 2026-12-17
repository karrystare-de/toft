"""What the tenants module's tests share: a Dispatcher without a tenant, as the tenant
commands run, and tenants made through it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE


@pytest.fixture
def tenants() -> Iterator[Dispatcher]:
    """A Dispatcher with no tenant and the tenant commands."""
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(MODULE)
        yield d


@pytest.fixture
def create(tenants: Dispatcher) -> Callable[..., Path]:
    """`create("acme", "beta")`: the tenants, made with `tenant.create`. Gives TOFT_HOME."""

    def make(*names: str) -> Path:
        for name in names:
            result = tenants.dispatch("tenant.create", name=name)
            assert result.status is Status.SUCCESS, result.errors
        return toft_home()

    return make
