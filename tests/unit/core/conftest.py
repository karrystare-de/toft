"""What the core tests share: tenants seeded straight into the tenant list."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from toft.core.tenant import TenantCatalog, TenantContext, toft_home


def _seed(*names: str, archived: Sequence[str] = ()) -> Path:
    home = toft_home()
    with TenantCatalog.at(home) as catalog:
        for name in names:
            for folder in TenantContext.at(home, name).folders.values():
                folder.mkdir(parents=True, exist_ok=True)
            catalog.add(name, None)
            if name in archived:
                catalog.set_archived(name, True)
    return home


@pytest.fixture
def seed() -> Callable[..., Path]:
    """`seed("personal", "acme", archived=("acme",))`: tenants in TOFT_HOME's tenant list,
    with their folders, as `tenant.create` leaves them, without the tenants module. Gives
    TOFT_HOME."""
    return _seed
