"""List and search over 5,000 saved queries: quick enough to type against."""

from __future__ import annotations

import dataclasses
import time

import pytest

from toft.artifacts import ArtifactCatalog
from toft.core.ids import new_id
from toft_query.catalog import QueryCatalog, QueryRow
from toft_query.files import digest

from .conftest import names, ok, save

QUERIES = 5000
REGIONS = ("EU", "US", "VN", "JP", "BR")


@pytest.fixture
def many(s):
    """5,000 queries of about 1 KB each, written to the two catalogs as saves write them."""
    first = save(s, name="orders", sql="SELECT 1", description="The first")
    with (
        ArtifactCatalog.for_tenant(s.context) as artifacts,
        QueryCatalog.for_tenant(s.context) as queries,
        artifacts.transaction(),
        queries.transaction(),
    ):
        row = artifacts.artifact(first["id"])
        assert row is not None
        for n in range(QUERIES - 1):
            id_, name = new_id(), f"q{n:04}-{REGIONS[n % 5].lower()}"
            made = dataclasses.replace(
                row, id=id_, name=name, name_key=name, description=f"Report {n}", tags=("sales",)
            )
            artifacts.add(made)
            sql = f"SELECT c{n}, amount FROM orders WHERE region = '{REGIONS[n % 5]}' -- "
            sql = (sql + "join of the daily totals by day and customer " * 20).encode()
            queries.keep(QueryRow(id=id_, engine="oracle", latest=1), sha256=digest(sql), sql=sql)
    return s


def test_list_and_search_stay_quick_with_5000_queries(many):
    def timed(operation: str, **params) -> tuple[float, list[str]]:
        start = time.perf_counter()
        found = names(many.dispatch(operation, **params))
        return time.perf_counter() - start, found

    took: dict[str, float] = {}
    took["list"], every = timed("query.list")
    assert len(every) == QUERIES
    took["one"], found = timed("query.search", text="c4321")
    assert found == ["q4321-us"]
    took["most"], found = timed("query.search", text="amount region daily", limit=20)
    assert len(found) == 20
    took["none"], found = timed("query.search", text="amount nowhere")
    assert found == []
    took["name"], found = timed("query.search", text="q43 vn", limit=100)
    assert found == [f"q43{n:02}-vn" for n in range(2, 100, 5)]
    print(took)
    # seconds here are tenths on a quiet machine: this bound is for a loaded one
    assert max(took.values()) < 5, took
    assert ok(many.dispatch("query.search", text="first"))["queries"][0]["name"] == "orders"
