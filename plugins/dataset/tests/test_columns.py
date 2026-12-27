"""`dataset.columns`: the columns of many tables, which finding a table by a column asks for. It
opens a table whose log is another than the caller knows, and stops after a while."""

from __future__ import annotations

from typing import Any

import deltalake
import pyarrow as pa
import pytest

from toft.core.scoped_paths import ScopedPath
from toft.testing import folder_link, ok
from toft_dataset import facts as facts_module
from toft_dataset.types.delta import commits

from .conftest import LINK_KINDS, lake_folder, orders, write


def columns(s, *tables: str, marks: tuple[str, ...] = ()) -> dict[str, Any]:
    names = list(tables or ("sales.orders",))
    return ok(s.read("dataset.columns", tables=names, marks=list(marks))).report


def of(s, table: str = "sales.orders") -> dict[str, Any]:
    (found,) = columns(s, table)["tables"]
    return found


def test_it_says_the_columns_and_their_types_in_their_order(t):
    found = of(t)
    assert found["columns"] == [
        ["id", "int64"],
        ["amt", "decimal128(18, 2)"],
        ["ts", "timestamp[us, tz=UTC]"],
        ["note", "string"],
    ]
    assert found["problem"] is None and found["mark"]


def test_a_table_whose_log_is_as_its_mark_says_is_not_opened(t, monkeypatch):
    before = of(t)

    def opened(*_: Any) -> Any:
        raise AssertionError("it was opened")

    with monkeypatch.context() as patch:
        patch.setattr(facts_module.delta_engine(), "open_table", opened)
        (same,) = columns(t, marks=(before["mark"],))["tables"]
    assert same == {"table": "sales.orders", "mark": before["mark"], "same": True}


def test_a_log_that_changes_during_the_quick_look_is_looked_at_as_any_other(t, monkeypatch):
    """A clean-up may take a commit away between the listing and the look at it."""
    mark = of(t)["mark"]
    real, gone = commits._stamp_of, [FileNotFoundError("a commit")]

    def stamp_of(log: Any) -> str:
        if gone:
            raise gone.pop()
        return real(log)

    with monkeypatch.context() as patch:
        patch.setattr(commits, "_stamp_of", stamp_of)
        (same,) = columns(t, marks=(mark,))["tables"]
    assert not gone and same == {"table": "sales.orders", "mark": mark, "same": True}


def test_a_look_at_tables_that_nobody_wrote_resolves_the_lakes_folder_once(t, monkeypatch):
    """A scoped path is resolved against the disk each time, 1 ms: of thousands of tables that is
    all that a look costs which finds nothing new, and so whoever looks would look seldom."""
    names = ["sales.orders", "sales.b", "sales.c", "sales.d"]
    for name in names[1:]:
        ok(write(t, name, orders(1)))
    marks = {row["table"]: row["mark"] for row in columns(t, *names)["tables"]}
    asked: list[ScopedPath] = []
    resolve = ScopedPath.os_path_to_read

    def counted(path: ScopedPath) -> Any:
        asked.append(path)
        return resolve(path)

    def resolved(*some: str) -> int:
        asked.clear()
        told = columns(t, *some, marks=tuple(marks[name] for name in some))["tables"]
        assert all(row.get("same") for row in told)
        return len(asked)

    with monkeypatch.context() as patch:
        patch.setattr(ScopedPath, "os_path_to_read", counted)
        assert resolved(*names) == resolved(names[0])


def test_a_column_that_another_program_added_is_told(t):
    before = of(t)
    more = orders(1).append_column("customer_id", pa.array([7]))
    folder = str(lake_folder(t) / "orders")
    deltalake.write_deltalake(folder, more, mode="append", schema_mode="merge")
    (now,) = columns(t, marks=(before["mark"],))["tables"]
    assert now["columns"][-1] == ["customer_id", "int64"] and now["mark"] != before["mark"]


def test_a_table_that_is_written_while_it_is_read_is_not_taken_for_known(t, monkeypatch):
    """Its mark is of before: the next look finds it changed, and reads it again."""
    engine, folder = facts_module.delta_engine(), str(lake_folder(t) / "orders")
    read = engine.typed_columns

    def written_meanwhile(found: Any) -> Any:
        said = read(found)
        more = orders(1).append_column("customer_id", pa.array([7]))
        deltalake.write_deltalake(folder, more, mode="append", schema_mode="merge")
        return said

    with monkeypatch.context() as patch:
        patch.setattr(engine, "typed_columns", written_meanwhile)
        before = of(t)
    assert "customer_id" not in dict(before["columns"])
    (now,) = columns(t, marks=(before["mark"],))["tables"]
    assert "customer_id" in dict(now["columns"])


def test_each_table_that_cannot_be_told_of_has_its_own_error(t):
    ok(write(t, "sales.emptied", orders(2)))
    (lake_folder(t) / "emptied" / "_delta_log" / f"{0:020}.json").write_bytes(b"")
    names = ["sales.emptied", "sales.gone", "elsewhere.orders", "no name", "sales.orders"]
    found = columns(t, *names)["tables"]
    assert [row["problem"] and row["problem"]["code"] for row in found] == [
        "TABLE_UNREADABLE", "TABLE_NOT_FOUND", "LAKE_NOT_FOUND", "INVALID_NAME", None,
    ]  # fmt: skip
    assert all(row["mark"] == "" and row["columns"] == [] for row in found[:-1])


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_in_the_place_of_a_table_is_not_followed(t, kind):
    folder_link(lake_folder(t) / "copy", lake_folder(t) / "orders", kind)
    assert of(t, "sales.copy")["problem"]["code"] == "TABLE_IS_LINK"


def test_it_stops_after_a_while_and_names_what_is_left(t, monkeypatch):
    ok(write(t, "sales.b", orders(1)))
    monkeypatch.setattr(facts_module, "LOOKS_S", 0.0)
    said = columns(t, "sales.orders", "sales.b")
    assert [row["table"] for row in said["tables"]] == ["sales.orders"]  # one at least
    assert said["left"] == ["sales.b"]
    refused = t.read("dataset.columns", tables=["sales.orders"], marks=["a", "b"])
    assert refused.errors[0].code == "INVALID_PARAMS" and refused.errors[0].hint


def test_the_columns_of_a_very_wide_table_and_their_names_are_cut(t, monkeypatch):
    monkeypatch.setattr(facts_module, "COLUMNS", 3)
    ok(write(t, "sales.wide", pa.table({"c" * 900: [1]})))
    assert [name for name, _ in of(t)["columns"]] == ["id", "amt", "ts"]
    assert of(t, "sales.wide")["columns"] == [["c" * 200, "int64"]]
