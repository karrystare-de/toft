"""SQL that compares the texts of a merged table. deltalake writes a merge's files with another of
Arrow's text types than an append's, and Arrow can't compare it with the text of a filter."""

from __future__ import annotations

import datetime as dt
import decimal
import time
from typing import Any

import pyarrow as pa
import pyarrow.dataset as pads
import pyarrow.parquet as pq
import pytest

from toft_dataset.types.delta import tables

from .conftest import contract, error, lake_folder, ok, write

TABLE = "sales.orders"
DAY = dt.date(2026, 12, 1)


def orders(ids: range, status: str | None) -> pa.Table:
    n = len(ids)
    return pa.table({
        "id": ids,
        "status": pa.array([status] * n, pa.string()),
        "raw": [(status or "").encode()] * n,
        "tags": [[status]] * n,
        "goes": [{"place": status}] * n,
        "day": [DAY + dt.timedelta(days=i) for i in ids],
        "amount": pa.array([decimal.Decimal(i) for i in ids], pa.decimal128(12, 2)),
    })  # fmt: skip


@pytest.fixture
def merged(s: Any) -> Any:
    """Orders 0 to 9: open, those from 5 on paid by a merge, and 9 without a status."""
    ok(write(s, TABLE, orders(range(7), "open")))
    ok(write(s, TABLE, orders(range(5, 9), "paid"), mode="merge", keys=["id"]))
    ok(write(s, TABLE, orders(range(9, 10), None), mode="merge", keys=["id"]))
    return s


def found(s: Any, where: str) -> list[int]:
    res = ok(s.dispatch("dataset.fetch_all", sql=f"SELECT id FROM {TABLE} WHERE {where}"))
    assert not res.warnings
    return sorted(res.value.column("id").to_pylist())


def test_a_merge_writes_another_text_type(merged):
    """What this file is about. Once it is no longer so, `engine._rows_of` can go."""
    kept = [pq.read_schema(f).field("status").type for f in lake_folder(merged).rglob("*.parquet")]
    assert pa.string_view() in kept


@pytest.mark.parametrize(
    ("where", "ids"),
    [
        ("status = 'open'", [0, 1, 2, 3, 4]),
        ("status <> 'open'", [5, 6, 7, 8]),
        ("status IN ('paid', 'void')", [5, 6, 7, 8]),
        ("status > 'open'", [5, 6, 7, 8]),
        ("status BETWEEN 'a' AND 'p'", [0, 1, 2, 3, 4]),
        ("status LIKE 'pa%'", [5, 6, 7, 8]),
        ("status IS NULL", [9]),
        ("status IS NOT NULL AND id > 6", [7, 8]),
        ("status = 'paid' AND id < 7 AND day > DATE '2026-12-06'", [6]),
        ("raw = 'paid'::BLOB", [5, 6, 7, 8]),
        ("tags[1] = 'paid'", [5, 6, 7, 8]),
        ("goes.place = 'paid'", [5, 6, 7, 8]),
        ("amount = 6 OR status = 'none'", [6]),
    ],
)
def test_a_query_compares_the_texts(merged, where, ids):
    assert found(merged, where) == ids


def test_a_query_joins_and_reads_an_older_version_by_a_text(merged):
    sql = (
        f"SELECT a.id FROM {TABLE} a JOIN {TABLE} b USING (status) "
        "WHERE b.id = 5 AND a.status = 'paid' ORDER BY 1"
    )
    assert ok(merged.dispatch("dataset.fetch_all", sql=sql)).value["id"].to_pylist() == [5, 6, 7, 8]
    sql = "SELECT count(*) AS n FROM sales.\"orders@1\" WHERE status = 'paid'"
    assert ok(merged.dispatch("dataset.fetch_all", sql=sql)).value.to_pylist() == [{"n": 4}]


def test_a_contract_about_a_text_holds_and_the_next_write_goes_on(merged):
    known = {"type": "accepted_values", "column": "status", "values": ["open", "paid"]}
    ruled = {"type": "sql", "sql": "SELECT * FROM data WHERE status = 'void'"}
    ok(contract(merged, TABLE, rules=[known, ruled]))
    ok(write(merged, TABLE, orders(range(20, 21), "open")))
    ok(write(merged, TABLE, orders(range(20, 22), "paid"), mode="merge", keys=["id"]))
    broken = error(write(merged, TABLE, orders(range(30, 31), "void")))
    assert broken.code == "CONTRACT_FAILED"
    ok(merged.dispatch("dataset.check", table=TABLE, rules=[known, ruled]))
    ok(merged.dispatch("dataset.reconcile", left=TABLE, right=TABLE, keys=["id"]))


def test_a_scan_that_fails_blames_no_table_that_can_be_read(merged, monkeypatch):
    """Whoever puts an older copy over a whole table loses what came since."""
    given = tables.to_filter

    def of_another_type(*read: Any) -> pads.Dataset:
        files = given(*read)
        place = files.schema.get_field_index("status")
        schema = files.schema.set(place, pa.field("status", pa.int64()))
        return pads.FileSystemDataset(
            list(files.get_fragments()), schema, files.format, files.filesystem
        )

    monkeypatch.setattr(tables, "to_filter", of_another_type)
    e = error(merged.dispatch("dataset.fetch_all", sql=f"SELECT status FROM {TABLE}"))
    assert e.code == "SQL_ERROR" and "backup" not in e.hint


# -- a table with very many columns of texts -----------------------------------------------------


def wide(ids: range, text: str, texts: int = 400) -> pa.Table:
    return pa.table({"id": ids} | {f"c{i}": [text] * len(ids) for i in range(texts)})


@pytest.mark.parametrize("texts", [20, 400], ids=["each by an expression", "looked into"])
def test_a_wide_table_s_texts_are_compared_after_a_merge_too(s, texts):
    ok(write(s, "sales.wide", wide(range(4), "open", texts)))
    first = ok(s.dispatch("dataset.fetch_all", sql="SELECT id FROM sales.wide WHERE c7 = 'open'"))
    assert sorted(first.value["id"].to_pylist()) == [0, 1, 2, 3]
    ok(write(s, "sales.wide", wide(range(2, 6), "paid", texts), mode="merge", keys=["id"]))
    given = "SELECT * FROM sales.wide WHERE c7 = 'paid' AND c8 <> 'open' ORDER BY id"
    res = ok(s.dispatch("dataset.fetch_all", sql=given))
    assert res.value.equals(wide(range(2, 6), "paid", texts)) and not res.warnings


def test_a_file_that_can_t_be_read_hides_no_text_of_another(s):
    """The query passes over that file, by what the log says of its ids, so it says nothing of it:
    and the texts of the merge's file are found as ever."""
    ok(write(s, "sales.wide", wide(range(4), "open", 900)))
    ok(write(s, "sales.wide", wide(range(2, 6), "paid", 900), mode="merge", keys=["id"]))
    before = set(lake_folder(s).rglob("*.parquet"))
    ok(write(s, "sales.wide", wide(range(100, 104), "paid", 900)))
    (late,) = set(lake_folder(s).rglob("*.parquet")) - before
    late.write_bytes(b"x" * late.stat().st_size)  # of another size it is refused before a query
    sql = "SELECT id FROM sales.wide WHERE id < 10 AND c7 = 'paid' ORDER BY id"
    res = ok(s.dispatch("dataset.fetch_all", sql=sql))
    assert res.value["id"].to_pylist() == [2, 3, 4, 5]


def test_a_query_of_many_texts_takes_about_as_long_as_one_of_many_numbers(s):
    """DuckDB's time for `SELECT * REPLACE (...)` grew with the square of the columns: 14 s for
    3,000 of them, where numbers took half a second."""
    many = 2_000
    texts = pa.table({f"c{i}": ["x", "y"] for i in range(many)})
    ok(write(s, "sales.texts", texts))
    ok(write(s, "sales.numbers", pa.table({f"c{i}": [1, 2] for i in range(many)})))
    took: dict[str, float] = {}
    for table in ("sales.texts", "sales.numbers") * 3:
        began = time.perf_counter()
        ok(s.dispatch("dataset.fetch_all", sql=f"SELECT c7 FROM {table}"))
        took[table] = min(time.perf_counter() - began, took.get(table, 60))
    assert took["sales.texts"] < 4 * took["sales.numbers"] + 0.5, took
