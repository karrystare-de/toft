"""What the core tests share: tenants seeded straight into the tenant list, and a way to make
a link to a folder."""

from __future__ import annotations

import sys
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


def _link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi  # Windows without the right to make symlinks still makes junctions

        _winapi.CreateJunction(str(target), str(path))


@pytest.fixture
def link() -> Callable[[Path, Path], None]:
    """`link(path, target)`: a link at `path` to the folder `target`, a symlink, or on
    Windows without the right to make one, a junction."""
    return _link
