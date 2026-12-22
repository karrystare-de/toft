"""The pipeline plugin's fixtures: a DuckDB connection locked in by core's sandbox, as the
pipeline's own steps will open one, and OPS put back after every test, so an op a test
registers is never there for the next."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.core.sql import sandbox_statements
from toft_pipeline.ops import OPS


@pytest.fixture(autouse=True)
def ops_put_back() -> Iterator[None]:
    before = dict(OPS)
    yield
    OPS.clear()
    OPS.update(before)


@pytest.fixture
def lists(tmp_path: Path) -> Path:
    """The one folder the sandboxed connection may read: where list variables' Parquet files
    are written, as a run's temp scope will hold them."""
    folder = tmp_path / "lists"
    folder.mkdir()
    return folder


@pytest.fixture
def sandboxed(tmp_path: Path, lists: Path) -> Iterator[Any]:
    """An in-memory DuckDB connection under `toft.core.sql`'s sandbox: files only in `lists`,
    its spill files under `tmp_path`, no extension."""
    import duckdb

    con = duckdb.connect()
    try:
        for statement in sandbox_statements([lists], tmp_path):
            con.execute(statement)
        yield con
    finally:
        con.close()
