"""The level of the sweep, for its tests: made once for a worker, and put back after each."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator

import pytest

from .level import Level, Place, empty_level, filled_level, stand_ins

type PlaceFor = Callable[[str], Place]


@pytest.fixture(scope="package")
def level(tmp_path_factory) -> Level:
    return filled_level(tmp_path_factory.mktemp("sweep") / "level")


@pytest.fixture(scope="package")
def nothing(tmp_path_factory) -> Level:
    return empty_level(tmp_path_factory.mktemp("sweep") / "level")


@pytest.fixture
def place(level, monkeypatch, process_watch) -> Iterator[PlaceFor]:
    """`place(operation)`: the level, with the operation's own call to make in it."""
    with places(level, monkeypatch, process_watch) as of:
        yield of


@pytest.fixture
def empty_place(nothing, monkeypatch, process_watch) -> Iterator[PlaceFor]:
    """`place` in a level with nothing in it, which has no call to make: for what is said of the
    params alone. It is made in a tenth of the time."""
    with places(nothing, monkeypatch, process_watch) as of:
        yield of


@contextlib.contextmanager
def places(level: Level, monkeypatch, process_watch) -> Iterator[PlaceFor]:
    made: list[Place] = []

    def of(operation: str) -> Place:
        made.append(Place(level, operation, monkeypatch, process_watch))
        return made[-1]

    with stand_ins(monkeypatch, level.folder, level.behind):
        yield of
        for at in made:
            at.closed()
