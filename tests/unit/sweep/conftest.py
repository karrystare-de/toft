"""The level of the sweep, for its tests: made once for a worker, and put back after each."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from .level import Level, Place, filled_level, stand_ins

type PlaceFor = Callable[[str], Place]


@pytest.fixture(scope="package")
def level(tmp_path_factory) -> Iterator[Level]:
    with filled_level(tmp_path_factory.mktemp("sweep") / "level") as made:
        yield made


@pytest.fixture
def place(level, monkeypatch, process_watch) -> Iterator[PlaceFor]:
    """`place(operation)`: the level, with the operation's own call to make in it."""
    made: list[Place] = []

    def of(operation: str) -> Place:
        made.append(Place(level, operation, monkeypatch, process_watch))
        return made[-1]

    with stand_ins(monkeypatch, level.folder):
        yield of
        for at in made:
            at.closed()
