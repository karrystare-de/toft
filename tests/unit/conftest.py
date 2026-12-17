"""What every unit test may use: a link to a folder, of each kind the system makes, and
tenants made as the owner makes them."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

# Windows has junctions as well as symlinks; a planted link of either kind must be caught.
LINK_KINDS = ("symlink", "junction") if sys.platform == "win32" else ("symlink",)


def _link(path: Path, target: Path, kind: str = "symlink") -> None:
    if kind == "symlink":
        try:
            path.symlink_to(target, target_is_directory=True)
            return
        except OSError:
            if sys.platform != "win32":
                raise
            # Windows without the right to make symlinks still makes junctions
    import _winapi

    _winapi.CreateJunction(str(target), str(path))


@pytest.fixture
def link() -> Callable[..., None]:
    """`link(path, target, kind="symlink")`: a link at `path` to the folder `target`. `kind`
    is `symlink` or, on Windows, `junction` (also what a symlink falls back to on Windows
    without the right to make one)."""
    return _link


@pytest.fixture(params=LINK_KINDS)
def link_kind(request: pytest.FixtureRequest) -> str:
    """Each kind of link the system makes: a test that takes it runs once per kind."""
    return request.param


@pytest.fixture
def create() -> Callable[..., Path]:
    """`create("acme", "beta")`: the tenants (and personal, with the first), made with
    `tenant.create` through a Dispatcher with no tenant, as the owner makes them. Gives
    TOFT_HOME."""
    from toft.contracts import Status
    from toft.core.tenant import toft_home
    from toft.dispatch import Dispatcher, NullRunStore
    from toft.tenants import MODULE as TENANTS

    def make(*names: str) -> Path:
        with Dispatcher(None, {}, NullRunStore()) as tenants:
            tenants.register(TENANTS)
            for name in names:
                result = tenants.dispatch("tenant.create", name=name)
                assert result.status is Status.SUCCESS, result.errors
        return toft_home()

    return make
