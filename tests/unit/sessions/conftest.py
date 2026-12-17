"""What the sessions module's tests share: tenants made through the tenant commands."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE as TENANTS


@pytest.fixture
def create() -> Callable[..., Path]:
    """`create("acme", "beta")`: the tenants (and personal, with the first), made with
    `tenant.create` as the owner makes them. Gives TOFT_HOME."""

    def make(*names: str) -> Path:
        with Dispatcher(None, {}, NullRunStore()) as tenants:
            tenants.register(TENANTS)
            for name in names:
                result = tenants.dispatch("tenant.create", name=name)
                assert result.status is Status.SUCCESS, result.errors
        return toft_home()

    return make
