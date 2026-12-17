"""What the tenants module's tests share: a Dispatcher without a tenant, as the tenant
commands run. Tenants are made with the unit tests' `create`."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE


@pytest.fixture
def tenants() -> Iterator[Dispatcher]:
    """A Dispatcher with no tenant and the tenant commands."""
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(MODULE)
        yield d
