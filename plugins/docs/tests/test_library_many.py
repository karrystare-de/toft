"""A library of thousands of files answers as one of ten does: what is asked of the disk or of a
catalog once is not asked again for each file."""

from __future__ import annotations

import os

import pytest

from toft.core.catalog import Catalog

from .conftest import new, ok
from .library import put


@pytest.fixture
def asks(s, monkeypatch):
    """How often a call has the way to a path followed, and how often it asks a catalog."""

    def count(operation: str, **params) -> tuple[int, int]:
        asked = {"path": 0, "catalog": 0}
        real, query = os.path.realpath, Catalog.query

        def followed(*args, **kwargs):
            asked["path"] += 1
            return real(*args, **kwargs)

        def queried(*args, **kwargs):
            asked["catalog"] += 1
            return query(*args, **kwargs)

        with monkeypatch.context() as m:
            m.setattr(os.path, "realpath", followed)
            m.setattr(Catalog, "query", queried)
            ok(s.dispatch(operation, **params))
        return asked["path"], asked["catalog"]

    return count


def test_no_call_looks_at_the_way_to_each_file(s, asks):
    doc = new(s, "Plan", text="")
    calls = {
        "docs.library_list": {"status": "all"},
        "docs.library_shown": {"doc": doc, "links": [f"![[{n}.bin]]" for n in range(12)]},
        "docs.doctor": {},
    }
    put(s, "0.bin", b"0")
    put(s, "1.bin", b"1")
    with_two = {name: asks(name, **params) for name, params in calls.items()}
    for n in range(2, 12):
        put(s, f"{n}.bin", b"%d" % n)
    for name, params in calls.items():
        assert asks(name, **params)[0] == with_two[name][0], name


def test_adding_one_among_many_of_its_size_asks_no_more_than_among_two(s, asks):
    def adding(n: int) -> tuple[int, int]:
        """What adding the file `n` asks, when the ones before it are there."""
        return asks("docs.library_put", value=b"%04d" % n, name=f"{n}.bin")

    for n in range(2):
        put(s, f"{n}.bin", b"%04d" % n)
    among_two = adding(2)
    for n in range(3, 12):
        put(s, f"{n}.bin", b"%04d" % n)
    assert adding(12) == among_two
