"""Reading a file in a scope: the fetch verbs, the level of the rows, the columns picked and
the file column, and the refusals made while planning (a lake's files, a missing file)."""

from __future__ import annotations

import sys
from typing import ClassVar, get_args

import pyarrow as pa
import pytest

from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.dispatch.files import FileFormat
from toft.testing import inline_session
from toft_files.handlers import READERS, Read
from toft_files.params import SourceParams

from .files_helpers import (
    CLOSE_IT,
    READ_IT,
    cannot_open,
    error,
    explain,
    fetch,
    never_shown,
    ok,
    put,
    put_parquet,
)

ORDERS = pa.table({"id": pa.array([1, 2, 3], pa.int64()), "note": ["a", "b", "c"]})


def test_fetch_all_reads_a_parquet_file_in_a_folder(s):
    path = put_parquet(s, "2026/orders.parquet", ORDERS)
    res = ok(fetch(s, "2026/orders.parquet"))
    assert res.value.equals(ORDERS)
    assert res.report["format"] == "parquet" and res.report["input_count"] == 1
    assert res.report["inputs"] == [{"path": "2026/orders.parquet", "bytes": path.stat().st_size}]
    assert "options" not in res.report  # no option differs from its default
    assert res.metrics["rows"] == 3
    assert res.classification == "internal"


def test_fetch_one_and_fetch_many(s):
    put_parquet(s, "orders.parquet", ORDERS)
    one = ok(fetch(s, "orders.parquet", verb="fetch_one"))
    assert one.value.to_pylist() == [{"id": 1, "note": "a"}]
    cur = ok(fetch(s, "orders.parquet", verb="fetch_many", size=2))
    assert cur.value.num_rows == 2 and cur.report["done"] is False
    last = ok(s.next_batch(cur.run_id))
    assert last.value.to_pylist() == [{"id": 3, "note": "c"}]


def test_rows_take_the_level_of_the_scope_holding_the_file(s):
    """storage.path says the level of what is under the path; no scope holds another, so it
    is the scope's own."""
    ok(s.dispatch("storage.create", scope="hr", classification="restricted"))
    put_parquet(s, "pay.parquet", ORDERS, scope="hr")
    res = ok(fetch(s, "pay.parquet", scope="hr"))
    assert res.classification == "restricted"


def test_a_lake_s_files_are_refused_while_planning(s):
    ok(s.dispatch("storage.create", scope="lakes/sales", kind="lake"))
    put_parquet(s, "orders/part-0.parquet", ORDERS, scope="lakes/sales")
    res = fetch(s, "orders/part-0.parquet", scope="lakes/sales")
    e = error(res)
    assert e.code == "LAKE_FILES_REFUSED"
    assert "toft dataset fetch-all ALIAS.TABLE" in e.hint
    planned = explain(s, scope="lakes/sales", dir="orders", name="part-0.parquet")
    assert error(planned).code == "LAKE_FILES_REFUSED"


def test_missing_file_suggests_close_names_and_the_search_that_lists_them(s):
    put_parquet(s, "2026/12/orders.parquet", ORDERS)
    put_parquet(s, "2026/12/order.parquet", ORDERS)
    e = error(fetch(s, "2026/12/ordrs.parquet"))
    assert (e.code, e.category) == ("FILE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert e.message == "no file 2026/12/ordrs.parquet in raw"
    assert "`orders.parquet`" in e.hint and "`order.parquet`" in e.hint
    assert "toft storage search --scope raw --name '*'" in e.hint
    # the plan finds it: explain fails the same way, before a runtime starts
    planned = explain(s, scope="raw", dir="2026/12", name="ordrs.parquet")
    assert error(planned).code == "FILE_NOT_FOUND"


def test_missing_file_gives_three_close_names_at_most(s):
    for n in range(5):
        put(s, f"d/orders_{n}.csv", "id\n1\n")
    e = error(fetch(s, "d/orders_.csv"))
    assert e.hint.count("`orders_") == 3


def test_a_folder_is_not_a_file(s):
    put_parquet(s, "2026/orders.parquet", ORDERS)
    e = error(fetch(s, "2026", format="parquet"))
    assert e.code == "NOT_A_FILE"
    assert "name='*.csv'" in e.hint


def test_every_file_format_has_a_reader():
    """Every format FileSource names is read here, by a reader under types/, so the plugin
    never meets a format it cannot read: a format added to FileFormat fails this test until
    it has a reader."""
    assert set(get_args(FileFormat)) == set(READERS)


def test_unreadable_parquet_names_the_file_never_its_content(s):
    put(s, "broken.parquet", "id,secret\n1,hunter2\n")
    res = fetch(s, "broken.parquet")
    e = error(res)
    assert e.code == "PARQUET_UNREADABLE"
    assert "broken.parquet" in e.message
    never_shown(s, res, "hunter2")


@pytest.mark.parametrize(
    ("name", "code", "options"),
    [
        ("a.csv", "CSV_UNREADABLE", {}),
        ("a.json", "JSON_UNREADABLE", {}),
        ("a.jsonl", "JSON_UNREADABLE", {}),
        ("a.parquet", "PARQUET_UNREADABLE", {}),
        ("a.xlsx", "EXCEL_UNREADABLE", {}),
        ("a.xml", "XML_UNREADABLE", {"xml": {"records": "r/o"}}),
    ],
    ids=["csv", "json", "jsonl", "parquet", "excel", "xml"],
)
@pytest.mark.parametrize(
    ("winerror", "hint", "category"),
    [(32, CLOSE_IT, ErrorCategory.RESOURCE), (None, READ_IT, ErrorCategory.PERMISSION)],
    ids=["held-open", "not-readable"],
)
def test_a_file_that_cannot_be_opened_says_why_in_every_reader(
    s, monkeypatch, name, code, options, winerror, hint, category
):
    """Every reader names a file it can't open alike: its code, the file, and a hint for a
    file another program holds open (Excel's) or one the user may not read, not the hint
    about a broken file in another format."""
    put(s, f"in/{name}", "id\n1\n")
    cannot_open(monkeypatch, name, winerror)
    e = error(fetch(s, f"in/{name}", **options))
    assert (e.code, e.category, e.hint) == (code, category, hint)
    assert e.message == f"in/{name} could not be read (PermissionError)"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' sharing modes")
@pytest.mark.parametrize(
    ("name", "code"), [("held.json", "JSON_UNREADABLE"), ("held.xlsx", "EXCEL_UNREADABLE")]
)
def test_a_file_held_open_for_real_says_to_close_the_program(s, name, code):
    """Held with no sharing, as Excel holds a file it shows: Python's open() says errno 13
    alone, and the reader still tells it from a permission."""
    import _winapi

    path = put(s, f"in/{name}", '[{"id": 1}]')
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        e = error(fetch(s, f"in/{name}"))
    finally:
        _winapi.CloseHandle(handle)
    assert (e.code, e.category, e.hint) == (code, ErrorCategory.RESOURCE, CLOSE_IT)
    assert "Excel" in e.hint


def test_columns_pick_and_order_the_columns(s):
    put_parquet(s, "orders.parquet", ORDERS)
    res = ok(fetch(s, "orders.parquet", columns=("note", "id")))
    assert res.value.column_names == ["note", "id"]


def test_columns_typo_suggests_name(s):
    put_parquet(s, "orders.parquet", pa.table({"id": [1], "amount": ["hunter2"]}))
    res = fetch(s, "orders.parquet", columns=("id", "amout"))
    e = error(res)
    assert e.code == "COLUMN_NOT_FOUND"
    assert "`amount`" in e.hint
    never_shown(s, res, "hunter2")


@pytest.mark.parametrize("columns", [(), ("id", "id"), ("",)])
def test_columns_that_name_nothing_are_refused(s, columns):
    put_parquet(s, "orders.parquet", ORDERS)
    assert error(fetch(s, "orders.parquet", columns=columns)).code == "INVALID_PARAMS"


def test_file_column_names_each_row_s_file(s):
    put_parquet(s, "2026/orders.parquet", ORDERS)
    res = ok(fetch(s, "2026/orders.parquet", add_file_column="_file"))
    assert res.value.column_names == ["id", "note", "_file"]
    assert res.value.column("_file").to_pylist() == ["2026/orders.parquet"] * 3
    assert res.value.schema.field("_file").type == pa.string()


def test_file_column_that_clashes_with_the_data_is_refused(s):
    put_parquet(s, "orders.parquet", pa.table({"id": [1], "_file": ["hunter2"]}))
    res = fetch(s, "orders.parquet", add_file_column="_file")
    e = error(res)
    assert e.code == "FILE_COLUMN_CLASH"
    never_shown(s, res, "hunter2")
    # picking the other columns leaves no clash
    res = ok(fetch(s, "orders.parquet", columns=("id",), add_file_column="_file"))
    assert res.value.column_names == ["id", "_file"]


def test_empty_parquet_gives_its_columns_and_no_rows(s):
    put_parquet(s, "empty.parquet", ORDERS.slice(0, 0))
    res = ok(fetch(s, "empty.parquet"))
    assert res.value.num_rows == 0
    assert res.value.column_names == ["id", "note"]


def test_a_stricter_level_the_calling_operation_passes_is_kept():
    """A file in a temp scope is internal, unless the operation reading it (a shortcut
    reading its own download) passes its source's stricter level; so is an outside file."""
    temp = {"scope": "01TEMP", "kind": "temp", "scope_level": "internal", "level": "internal"}

    def ask(operation, **params):
        assert (operation, params["scope"]) == ("storage.path", "01TEMP")
        return temp

    for given, expected in (
        (None, "internal"),
        ("public", "internal"),
        ("restricted", "restricted"),
    ):
        params = SourceParams(scope="01TEMP", name="a.csv", classification=given)
        assert Read.planned_classification(params, ask) == expected
        assert Read.classification_origin(params, ask) == "scope:01TEMP"


class Borrower(Handler):
    """Reads a scope's file as a shortcut would its own download."""

    name = "borrower.read"
    module = "borrower"
    params_cls = Params
    safety_tier = "S0"
    runs_in = "runtime"
    asked: ClassVar = {
        "scope": "hr", "name": "a.csv", "classification": "public", "level_from": "a friend",
    }  # fmt: skip

    @classmethod
    def plan(cls, params, planner):
        planner.child("files.fetch_all", **cls.asked)

    def on_handle(self, request):
        res = self.context.dispatch("files.fetch_all", **self.asked)
        return Outcome(report={"rows": res.value.num_rows})


def test_what_set_the_level_is_said_of_a_shortcut_s_own_file_only():
    """`level_from` stands in for the scope's level, which only the call's own temp scope
    lacks: with another scope it would hide that scope's."""
    borrower = ModuleSpec("borrower", ModuleConfig, (Borrower,))
    with inline_session(modules=(borrower,)) as s:
        ok(s.dispatch("storage.create", scope="hr", classification="restricted"))
        put(s, "a.csv", "id\n1\n", scope="hr")
        e = error(s.dispatch("borrower.read"))
    assert e.code == "INVALID_PARAMS" and "level_from" in e.message and "classification" in e.hint


def test_a_file_without_an_extension_needs_format(s):
    put(s, "x/export", "id\n1\n")
    e = error(fetch(s, "x/export"))
    assert e.code == "FORMAT_REQUIRED" and "format='csv'" in e.hint
    assert ok(fetch(s, "x/export", format="csv")).value.num_rows == 1


def test_run_history_keeps_the_format_and_the_input_count(s):
    put(s, "d/a_1.csv", "id\n1\n")
    put(s, "d/a_2.csv", "id\n2\n")
    res = ok(fetch(s, "d/a_*.csv"))
    assert res.report["input_count"] == 2 and len(res.report["inputs"]) == 2
    kept = ok(s.dispatch("runs.show", run_id=res.run_id)).report["result"]
    assert kept["report"] == {"format": "csv", "input_count": 2}
    assert kept["metrics"] == {"rows": 2}
