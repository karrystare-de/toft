"""What the core tests share: a way to make a link to a folder."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest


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
