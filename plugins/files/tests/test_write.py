"""files.write: the call's value (an Arrow table or stream) as a file in a scope, made in a
temp scope and moved into place by storage.write_file, which tests the scope, the level and
if_exists (ported from debox). What each format can hold is `toft.dispatch.row_files`'
(tests/unit/dispatch/test_row_files.py); Excel's is in test_write_excel.py."""

from __future__ import annotations

import codecs
import decimal
import hashlib
import inspect
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import toft_files
from toft.contracts import ErrorCategory
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.testing import held_open, inline_session, on_each_move

from .files_helpers import error, fetch, folder, never_shown, ok, temp_scopes

ORDERS = pa.table({"id": [1, 2, 3], "name": ["a", "b", "c"]})


def write(s, value=None, **params):
    params.setdefault("to_scope", "work")
    return s.dispatch("files.write", value, **params)


def batches_of(pulled: list[int], count: int = 3):
    """A stream of `count` batches that notes each one as it is pulled."""

    def batches():
        for i in range(count):
            pulled.append(i)
            yield pa.record_batch({"id": [i, i + 10]})

    return pa.RecordBatchReader.from_batches(pa.schema({"id": pa.int64()}), batches())


def test_write_parquet_via_storage(s, work):
    res = ok(write(s, ORDERS, to_dir="t", to_name="one.parquet"))
    target = work / "t" / "one.parquet"
    assert pq.read_table(target).equals(ORDERS)
    report = res.report
    assert report["scope"] == "work" and report["path"] == "t/one.parquet"
    assert report["format"] == "parquet" and report["rows"] == 3
    assert report["action"] == "written" and report["classification"] == "internal"
    assert report["bytes"] == target.stat().st_size > 0
    assert report["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert "classification_override" not in report
    # storage tested where it goes, then moved it into place: child runs of this one
    runs = ok(s.dispatch("runs.list", operation="storage.write_file", all=True)).report["runs"]
    assert runs and {r["parent"] for r in runs} == {res.run_id}
    assert temp_scopes(s) == []

    pulled: list[int] = []
    got = ok(write(s, batches_of(pulled), to_name="two.parquet")).report
    assert got["rows"] == 6 and pulled == [0, 1, 2]
    assert pq.read_table(work / "two.parquet").num_rows == 6
    batch = pa.record_batch({"id": [7]})  # a single batch is an Arrow stream too
    assert ok(write(s, batch, to_name="three.parquet")).report["rows"] == 1

    e = error(write(s, b"x", to_name="x.parquet"))
    assert e.code == "INVALID_PARAMS" and "Arrow" in e.message and "s.files.write" in e.hint
    assert not (work / "x.parquet").exists() and temp_scopes(s) == []


def test_a_stream_of_arrays_is_not_a_table(s, work):
    """A ChunkedArray is an Arrow stream too, of arrays, not rows: the same INVALID_PARAMS as
    any other value that isn't a table."""
    e = error(write(s, pa.chunked_array([[1, 2]]), to_name="a.parquet"))
    assert e.code == "INVALID_PARAMS" and "a ChunkedArray" in e.message
    assert "s.files.write" in e.hint
    assert list(work.iterdir()) == [] and temp_scopes(s) == []


def test_write_needs_a_value_from_python(s, work, cli):
    e = error(write(s, to_name="a.parquet"))
    assert e.code == "VALUE_REQUIRED" and "s.files.write(table" in e.hint
    code, out, err = cli("files", "write", "--to-scope", "work", "--to-name", "a.parquet")
    assert code == 2 and "error VALUE_REQUIRED" in err and "s.files.write(table" in err
    assert list(work.iterdir()) == []


def test_the_facade_takes_the_table_first(s, work):
    params = inspect.signature(s.files.write).parameters
    names = list(params)
    assert names[0] == "value" and params["value"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert {"to_scope", "to_dir", "to_name", "format", "csv", "parquet"} <= set(names)
    assert params["to_scope"].kind is inspect.Parameter.KEYWORD_ONLY
    got = s.files.write(ORDERS, to_scope="work", to_name="a.parquet")
    assert got["rows"] == 3 and pq.read_table(work / "a.parquet").equals(ORDERS)
    assert s.files.write(value=ORDERS, to_scope="work", to_name="b.parquet")["rows"] == 3
    assert "fetch_all" in dir(s.files) and "write(value" in repr(s.files)
    assert s.files.fetch_all(scope="work", name="a.parquet").equals(ORDERS)


def test_write_csv_options(s, work):
    table = pa.table({"id": [1, 2], "note": ["x", None]})
    csv = {"delimiter": ";", "header": False, "null_values": ["NA", ""]}
    got = ok(write(s, table, to_name="a.csv", format="csv", csv=csv)).report
    assert got["format"] == "csv" and got["rows"] == 2
    assert (work / "a.csv").read_bytes() == b'1;"x"\n2;NA\n'  # a null is the first null value
    ok(write(s, table, to_name="b.csv", format="csv"))
    assert (work / "b.csv").read_bytes() == b'"id","note"\n1,"x"\n2,\n'

    def refused(csv: dict, *words: str) -> None:
        e = error(write(s, table, to_name="c.csv", format="csv", csv=csv))
        assert e.code == "INVALID_CONFIG", csv
        for word in words:
            assert word in e.message + e.hint, (csv, word)

    refused({"quote": "'"}, "quote")
    refused({"skip_rows": 1}, "skip_rows")
    refused({"types": {"id": "string"}}, "types")
    refused({"delimiter": '"'}, "delimiter")
    refused({"null_values": ['"NA"']}, "null")
    e = error(write(s, table, to_name="c.csv", format="csv", parquet={"compression": "gzip"}))
    assert e.code == "INVALID_PARAMS" and "`parquet`" in e.message and "csv={...}" in e.hint
    e = error(write(s, table, to_name="c.parquet", csv={"delimiter": ";"}))
    assert e.code == "INVALID_PARAMS" and "`csv`" in e.message and "parquet={...}" in e.hint
    assert not (work / "c.csv").exists() and temp_scopes(s) == []


def test_utf_8_sig_writes_a_bom(s, work):
    table = pa.table({"a": ["é"]})
    ok(write(s, table, to_name="a.csv", format="csv", csv={"encoding": "utf-8-sig"}))
    text = '"a"\n"é"\n'.encode()
    assert (work / "a.csv").read_bytes() == codecs.BOM_UTF8 + text
    ok(write(s, table, to_name="b.csv", format="csv", csv={"encoding": "UTF8"}))  # no BOM
    assert (work / "b.csv").read_bytes() == text


def test_a_csv_round_trip_keeps_leading_zeros_and_exact_decimals(s, work):
    amounts = pa.array([decimal.Decimal("1.50"), decimal.Decimal("20.25")], pa.decimal128(10, 2))
    table = pa.table({"code": ["007", "010"], "amount": amounts})
    ok(write(s, table, to_name="orders.csv", format="csv"))
    back = ok(fetch(s, "orders.csv", scope="work")).value
    assert back.column("code").to_pylist() == ["007", "010"]
    assert back.column("amount").to_pylist() == [decimal.Decimal("1.50"), decimal.Decimal("20.25")]
    assert pa.types.is_decimal(back.schema.field("amount").type)


def test_a_column_the_format_cannot_hold_is_named(s, work):
    table = pa.table({"id": [1], "tags": [["a", "b"]], "where": [{"x": 1}]})
    e = error(write(s, table, to_name="a.csv", format="csv"))
    assert e.code == "TYPE_NOT_WRITABLE"
    assert "`tags`" in e.message and "`where`" in e.message and "`id`" not in e.message
    assert "Parquet" in e.hint
    assert ok(write(s, table, to_name="a.parquet")).report["rows"] == 1  # Parquet holds them
    assert not (work / "a.csv").exists() and temp_scopes(s) == []


def test_bytes_are_refused_for_csv_before_a_row_is_read(s, work):
    pulled: list[int] = []
    blob = pa.array([b"\xff\x00hunter2"], pa.binary())

    def batches():
        pulled.append(1)
        yield pa.record_batch({"id": [1], "blob": blob})

    schema = pa.schema({"id": pa.int64(), "blob": pa.binary()})
    reader = pa.RecordBatchReader.from_batches(schema, batches())
    res = write(s, reader, to_name="a.csv", format="csv")
    e = error(res)
    assert e.code == "TYPE_NOT_WRITABLE" and e.category == "INVALID_INPUT"
    assert e.message == "a csv file can't hold `blob` (binary)" and "Parquet" in e.hint
    assert pulled == [] and temp_scopes(s) == []
    never_shown(s, res, "hunter2")
    for type_ in (pa.large_binary(), pa.binary(2)):  # every column of bytes
        table = pa.table({"b": pa.array([b"ab"], type_)})
        assert error(write(s, table, to_name="b.csv", format="csv")).code == "TYPE_NOT_WRITABLE"
    table = pa.table({"id": [1], "blob": blob})
    assert ok(write(s, table, to_name="a.parquet")).report["rows"] == 1  # Parquet holds bytes
    assert sorted(p.name for p in work.iterdir()) == ["a.parquet"]


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("full.parquet", {}),
        ("full.csv", {"format": "csv", "csv": {"encoding": "utf-8-sig"}}),
        ("full.json", {"format": "json"}),
        ("full.xml", {"format": "xml"}),
        ("full.xlsx", {"format": "xlsx"}),
    ],
)
def test_a_full_disk_is_disk_full(s, work, full_disk, name, params):
    full_disk()
    e = error(write(s, ORDERS, to_name=name, **params))
    assert e.code == "DISK_FULL" and e.category == "RESOURCE"
    assert e.hint == "Free space on the disk that holds TOFT_HOME, then try again."
    assert name in e.message and "was not kept" in e.message
    assert list(work.iterdir()) == [] and temp_scopes(s) == []


def test_parquet_compression(s, work):
    ok(write(s, ORDERS, to_name="a.parquet", parquet={"compression": "snappy"}))
    meta = pq.ParquetFile(work / "a.parquet").metadata
    assert meta.row_group(0).column(0).compression == "SNAPPY"
    ok(write(s, ORDERS, to_name="b.parquet"))  # zstd by default
    assert pq.ParquetFile(work / "b.parquet").metadata.row_group(0).column(0).compression == "ZSTD"
    e = error(write(s, ORDERS, to_name="c.parquet", parquet={"compression": "zsdt"}))
    assert e.code == "INVALID_CONFIG" and "Did you mean `zstd`?" in e.hint
    assert "snappy" in e.hint and not (work / "c.parquet").exists()


def test_a_name_whose_extension_says_another_format_is_refused(s, work):
    e = error(write(s, ORDERS, to_name="orders.csv"))  # format is parquet by default
    assert e.code == "INVALID_PARAMS" and "orders.parquet" in e.hint and "format='csv'" in e.hint
    e = error(write(s, ORDERS, to_name="orders.json", format="csv"))
    assert e.code == "INVALID_PARAMS" and "orders.csv" in e.hint
    e = error(write(s, ORDERS, to_name="orders_{date}.CSV"))  # the hint keeps the field
    assert e.code == "INVALID_PARAMS" and "orders_{date}.parquet" in e.hint
    assert "--format" not in e.hint  # Python only: there is no flag to type
    e = error(write(s, ORDERS, to_name="a.xlsm.csv", format="xlsx"))
    right = re.match(r"Name it (\S+), or", e.hint)[1]  # never a name that is refused
    assert right == "a.xlsm.xlsx" and ok(write(s, ORDERS, to_name=right, format="xlsx"))
    (work / right).unlink()
    e = error(write(s, ORDERS, to_name="orders.xlsm", format="xlsx"))
    assert e.code == "INVALID_PARAMS" and "macros" in e.message and "orders.xlsx" in e.hint
    ok(write(s, ORDERS, to_name="orders.ndjson", format="jsonl"))  # JSON Lines' other name
    ok(write(s, ORDERS, to_name="orders.dat"))  # an extension no format claims: as asked
    assert sorted(p.name for p in work.iterdir()) == ["orders.dat", "orders.ndjson"]


def test_write_needs_a_file_name(s, work):
    e = error(s.dispatch("files.write", ORDERS, to_scope="work"))
    assert e.code == "INVALID_PARAMS" and "to_name" in e.message
    for name in ("", ".", "a.parquet.", "a:b.parquet"):
        assert error(write(s, ORDERS, to_name=name)).code == "INVALID_NAME", name
    e = error(write(s, ORDERS, to_name="2026/a.parquet"))
    assert e.code == "INVALID_PARAMS" and "to_dir" in e.hint
    e = error(write(s, ORDERS, to_name="a?.parquet"))
    assert e.code == "INVALID_NAME"
    e = error(write(s, ORDERS, to_name="a.parquet", to_dir="../out"))
    assert e.code == "INVALID_PARAMS"
    assert list(work.iterdir()) == [] and temp_scopes(s) == []


def test_templates_fill_the_run_and_the_date(s, work):
    res = ok(write(s, ORDERS, to_dir="out/{date}", to_name="orders_{run_id}.parquet"))
    path = res.report["path"]
    assert path.startswith("out/2") and path.endswith(f"/orders_{res.run_id}.parquet")
    assert (work / path).is_file()
    e = error(write(s, ORDERS, to_name="{stem}.parquet"))
    assert e.code == "INVALID_PARAMS" and "{stem}" in e.message and "{run_id}" in e.hint


def test_write_classification_blocked_and_override_recorded(s):
    ok(s.dispatch("storage.create", scope="open", classification="public"))
    pulled: list[int] = []
    e = error(write(s, batches_of(pulled), to_scope="open", to_name="a.parquet"))
    assert e.code == "CLASSIFICATION_BLOCKED"  # a user's own value counts as internal
    assert "--allow-classification internal" in e.hint
    assert "toft storage mark open --classification internal" in e.hint
    assert pulled == [] and temp_scopes(s) == []  # refused before a row is read
    e = error(write(s, ORDERS, to_scope="open", to_name="a.parquet", allow_classification="public"))
    assert e.code == "CLASSIFICATION_BLOCKED"
    assert list(folder(s, "open").iterdir()) == []
    got = ok(
        write(s, ORDERS, to_scope="open", to_name="a.parquet", allow_classification="restricted")
    ).report
    assert got["classification_override"] == {
        "value": "internal",
        "scope": "public",
        "allowed": "restricted",
    }
    assert got["classification"] == "internal" and got["action"] == "written"

    ok(s.dispatch("storage.create", scope="strict", classification="restricted"))
    ok(s.dispatch("storage.create", scope="plain"))  # no level set means internal
    for scope in ("strict", "plain"):
        got = ok(write(s, ORDERS, to_scope=scope, to_name="x.parquet")).report
        assert "classification_override" not in got, scope


def test_write_if_exists_skip(s, work):
    first = ok(write(s, ORDERS, to_name="t.parquet")).report
    e = error(write(s, ORDERS, to_name="t.parquet"))
    assert e.code == "FILE_EXISTS" and "--if-exists overwrite" in e.hint
    pulled: list[int] = []
    got = ok(write(s, batches_of(pulled), to_name="t.parquet", if_exists="skip")).report
    assert got["action"] == "skipped" and "rows" not in got  # what is there, not what was not
    assert got["bytes"] == first["bytes"] and got["sha256"] == first["sha256"]
    assert pulled == [] and pq.read_table(work / "t.parquet").equals(ORDERS)
    got = ok(write(s, batches_of(pulled), to_name="t.parquet", if_exists="overwrite")).report
    assert got["action"] == "overwritten" and got["rows"] == 6
    assert pq.read_table(work / "t.parquet").num_rows == 6
    assert temp_scopes(s) == []


def test_write_dry_run_checks_and_writes_nothing(s, work):
    pulled: list[int] = []
    got = ok(write(s, batches_of(pulled), to_name="a.parquet", dry_run=True)).report
    assert got["action"] == "would_write" and got["dry_run"] is True and "rows" not in got
    assert got["path"] == "a.parquet" and pulled == []
    assert list(work.iterdir()) == [] and temp_scopes(s) == []
    ok(write(s, ORDERS, to_name="a.parquet"))
    assert error(write(s, ORDERS, to_name="a.parquet", dry_run=True)).code == "FILE_EXISTS"
    got = ok(write(s, ORDERS, to_name="a.parquet", if_exists="skip", dry_run=True)).report
    assert got["action"] == "would_skip"
    ok(s.dispatch("storage.create", scope="open", classification="public"))
    e = error(write(s, ORDERS, to_scope="open", to_name="a.parquet", dry_run=True))
    assert e.code == "CLASSIFICATION_BLOCKED"
    table = pa.table({"tags": [["a"]]})
    e = error(write(s, table, to_name="b.csv", format="csv", dry_run=True))
    assert e.code == "TYPE_NOT_WRITABLE"
    assert list(folder(s, "open").iterdir()) == [] and temp_scopes(s) == []


def test_a_folder_that_is_a_file_is_refused_in_the_dry_run_too(s, work):
    """`to_dir` names a file: the dry run and the write both say NOT_A_FOLDER."""
    (work / "a.txt").write_bytes(b"x")
    for dry_run in (True, False):
        res = write(s, ORDERS, to_dir="a.txt", to_name="b.parquet", dry_run=dry_run)
        e = error(res)
        assert e.code == "NOT_A_FOLDER" and "a.txt is a file" in e.message
    assert sorted(p.name for p in work.iterdir()) == ["a.txt"] and temp_scopes(s) == []


def test_a_temp_scope_storage_cannot_remove_is_a_warning(s, work, monkeypatch):
    """The file is written; the call's temp scope stays (a file in it held open, on
    Windows): TEMP_NOT_REMOVED with storage's reason and fix, and the session's sweep
    removes it later."""

    def busy(self, *args, **kw):
        exc = PermissionError(13, "The process cannot access the file")
        exc.winerror = 32
        raise exc

    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "rmdir", busy)
        res = ok(write(s, ORDERS, to_name="a.parquet"))
    (w,) = res.warnings
    assert w.code == "TEMP_NOT_REMOVED" and w.hint
    assert pq.read_table(work / "a.parquet").equals(ORDERS)
    assert len(temp_scopes(s)) == 1  # left for the sweep


def test_the_test_of_a_target_reads_apart_from_the_write_in_history(s, work):
    """storage.write_file keeps `action` and `dry_run`: files.write's test of the
    target and its write are told apart in run history (`toft runs list --where dry_run=true`)."""
    res = ok(write(s, ORDERS, to_name="a.parquet"))
    runs = ok(s.dispatch("runs.list", operation="storage.write_file", all=True)).report["runs"]
    assert {r["parent"] for r in runs} == {res.run_id}
    kept = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report["result"] for r in runs]
    assert [k["report"] for k in kept] == [
        {"action": "written", "dry_run": False},
        {"action": "would_write", "dry_run": True},
    ]
    dry = s.dispatch("runs.list", operation="storage.write_file", all=True, where="dry_run=true")
    assert [r["run_id"] for r in ok(dry).report["runs"]] == [runs[1]["run_id"]]


def test_a_lake_or_a_missing_scope_is_refused(s):
    ok(s.dispatch("storage.create", scope="lakes/sales", kind="lake"))
    e = error(write(s, ORDERS, to_scope="lakes/sales", to_name="a.parquet"))
    assert e.code == "LAKE_READ_ONLY"
    assert error(write(s, ORDERS, to_scope="nowhere", to_name="a.parquet")).code == (
        "SCOPE_NOT_FOUND"
    )
    assert temp_scopes(s) == []


def test_value_stream_failure_is_typed_and_cleaned_up(s, work):
    before = temp_scopes(s)

    def batches():
        yield pa.record_batch({"id": [1]})
        raise RuntimeError("source went away: secret=hunter2")

    reader = pa.RecordBatchReader.from_batches(pa.schema({"id": pa.int64()}), batches())
    res = write(s, reader, to_dir="t", to_name="x.parquet")
    e = error(res)
    assert e.code == "VALUE_STREAM_FAILED"
    assert e.category == "INVALID_INPUT" and "RuntimeError" in e.message
    assert "hunter2" not in e.message + e.hint and "data source" in e.hint
    never_shown(s, res, "hunter2")
    assert list(work.iterdir()) == []
    assert temp_scopes(s) == before == []  # the temp scope made for it is gone


def test_a_failed_move_into_place_leaves_no_temp_scope(s, work, monkeypatch):
    """The value is written, then storage cannot move it into place (Windows refuses to
    replace a file another program holds open): the file in the scope stays as it was, and
    the call's temp scope goes."""
    ok(write(s, ORDERS, to_name="a.parquet"))
    before = (work / "a.parquet").read_bytes()

    def busy(source, target):
        if source == target == "a.parquet":  # not the staged file's own making
            raise held_open()

    with monkeypatch.context() as m:
        on_each_move(m, busy)
        e = error(write(s, pa.table({"id": [9]}), to_name="a.parquet", if_exists="overwrite"))
    assert e.code == "RESOURCE_BUSY"
    assert (work / "a.parquet").read_bytes() == before
    assert sorted(p.name for p in work.iterdir()) == ["a.parquet"] and temp_scopes(s) == []


def test_a_long_to_name_is_written(s, work):
    """A to_name up to the 255-byte limit is written (its temp file used to pass it)."""
    name = "a" * 236 + ".csv"
    res = write(s, ORDERS, to_name=name, format="csv")
    if res.errors and res.errors[0].code == "PATH_TOO_LONG":
        pytest.skip("Windows long paths are off here: the whole path is too long")
    ok(res)
    assert [p.name for p in work.iterdir()] == [name]


@pytest.mark.parametrize("name", ["nul.parquet", "aux.parquet", "con"])
def test_a_reserved_to_name_says_the_whole_name_rule(s, work, name):
    """A reserved to_name gets the one wording of Windows' name rule."""
    e = error(write(s, ORDERS, to_name=name))
    assert e.code == "INVALID_NAME" and WINDOWS_NAME_RULE in e.hint
    assert list(work.iterdir()) == []


# -- JSON, JSON Lines and XML ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "name", "read"),
    [("json", "a.json", {}), ("jsonl", "a.jsonl", {}), ("xml", "a.xml", {"xml": "rows/row"})],
)
def test_text_formats_are_written_in_main_and_read_back(s, work, fmt, name, read):
    amounts = pa.array([decimal.Decimal("1.50"), None], pa.decimal128(38, 2))
    table = pa.table({"code": ["007", "=1+1"], "amount": amounts, "note": ['<a> & "b"\r\n', "é"]})
    got = ok(write(s, table, to_dir="out", to_name=name, format=fmt)).report
    assert got["format"] == fmt and got["rows"] == 2 and got["path"] == f"out/{name}"
    options = {k: {"records": v} for k, v in read.items()}
    if fmt == "xml":  # every value is text in XML: `types` says what it is
        options["xml"]["types"] = {"amount": "decimal128(38, 2)"}
    back = ok(fetch(s, f"out/{name}", scope="work", **options)).value
    assert back.to_pylist() == table.to_pylist()


def test_each_format_takes_its_own_options(s, work):
    ok(write(s, ORDERS, to_name="a.json", format="json", json={"records": "data.items"}))
    back = ok(fetch(s, "a.json", scope="work", json={"records": "data.items"})).value
    assert back.equals(ORDERS)
    ok(write(s, ORDERS, to_name="a.xml", format="xml", xml={"records": "orders/order"}))
    back = ok(fetch(s, "a.xml", scope="work", xml={"records": "orders/order"})).value
    assert back.column("name").to_pylist() == ["a", "b", "c"]
    for fmt, other in (("json", "xml"), ("xml", "json"), ("jsonl", "csv"), ("csv", "excel")):
        block = {"records": "a/b"} if other in ("xml", "json") else {"skip_rows": 1}
        e = error(write(s, ORDERS, to_name=f"b.{fmt}", format=fmt, **{other: block}))
        assert e.code == "INVALID_PARAMS" and f"`{other}`" in e.message, (fmt, other)
    assert sorted(p.name for p in work.iterdir()) == ["a.json", "a.xml"]


@pytest.mark.parametrize("fmt", ["csv", "json", "jsonl", "xml", "xlsx", "parquet"])
def test_a_table_with_no_rows_is_a_file_with_none(s, work, fmt):
    empty = ORDERS.slice(0, 0)
    assert ok(write(s, empty, to_name=f"a.{fmt}", format=fmt)).report["rows"] == 0
    options = {"xml": {"records": "rows/row"}} if fmt == "xml" else {}
    assert ok(fetch(s, f"a.{fmt}", scope="work", **options)).value.num_rows == 0


@pytest.mark.parametrize("fmt", ["csv", "json", "jsonl", "xml", "xlsx", "parquet"])
def test_a_table_with_no_columns_is_a_file_with_nothing(s, work, fmt):
    """What an empty JSON export reads as."""
    assert ok(write(s, pa.table({}), to_name=f"a.{fmt}", format=fmt)).report["rows"] == 0


def test_a_value_a_format_lacks_leaves_nothing_behind(s, work):
    """A value refused after rows were written: no file, no temp scope, and the value in no
    message, run or log."""
    for fmt, values in (("xml", ["ok", "hunter2\x01"]), ("xlsx", ["ok", "hunter2\x01"])):
        res = write(s, pa.table({"note": values}), to_name=f"a.{fmt}", format=fmt)
        e = error(res)
        assert e.code == "VALUE_NOT_WRITABLE" and "`note`" in e.message
        never_shown(s, res, "hunter2")
    res = write(s, pa.table({"x": [float("nan")]}), to_name="a.json", format="json")
    assert error(res).code == "VALUE_NOT_WRITABLE"
    assert list(work.iterdir()) == [] and temp_scopes(s) == []


def test_a_producers_own_refusal_keeps_its_code(s, work):
    """A stream of toft's own (rows another operation reads) fails with its own error."""

    def batches():
        yield pa.record_batch({"id": [1]})
        raise HandlerError(ErrorCategory.EXTERNAL, "SOURCE_LOST", "the source is gone", "Retry.")

    reader = pa.RecordBatchReader.from_batches(pa.schema({"id": pa.int64()}), batches())
    assert error(write(s, reader, to_name="a.parquet")).code == "SOURCE_LOST"
    assert list(work.iterdir()) == [] and temp_scopes(s) == []


def test_the_help_lists_every_formats_options(cli, capsys):
    with pytest.raises(SystemExit) as done:
        cli("files", "write", "--help")
    assert done.value.code == 0
    out = capsys.readouterr().out
    for word in ("--to-name", "--json-opts", "--excel", "--parquet", "--allow-classification"):
        assert word in out


@dataclass(frozen=True, kw_only=True)
class SaveParams(Params):
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Its values."})
    pack: bool = field(default=False, metadata={"help": "A zip of the scope, not a table."})


class Save(Handler):
    """Another module's operation, which is given values and makes a file named after the day."""

    name, module, params_cls, safety_tier = "maker.save", "maker", SaveParams, "S1"

    def on_handle(self, request: Request) -> Outcome:
        ending = "zip" if request.params.pack else "parquet"
        where = {"to_scope": "raw", "to_dir": "in", "to_name": f"saved_{{date}}.{ending}"}
        if request.params.pack:
            self.context.dispatch("files.pack", scope="raw", names=("a.txt",), **where)
        else:
            self.context.dispatch("files.write", pa.table({"n": [1]}), **where)
        return Outcome()


@pytest.mark.parametrize("pack", [False, True])
def test_history_does_not_say_which_of_its_caller_s_values_is_in_the_name(pack):
    """`in/saved_<redacted>.zip` beside the `to_name` it comes from would."""
    given = {"binds": {"day": f"{datetime.now():%Y-%m-%d}"}, "pack": pack}
    maker = ModuleSpec("maker", ModuleConfig, (Save,))
    with inline_session(modules=(toft_files.MODULE, maker)) as s:
        ok(s.dispatch("storage.create", scope="raw"))
        ok(s.dispatch("storage.write_file", b"a", scope="raw", path="a.txt"))
        ok(s.dispatch("maker.save", **given))
        assert error(s.dispatch("maker.save", **given)).code == "FILE_EXISTS"
        runs = ok(s.dispatch("runs.list", all=True, limit=50)).report["runs"]
        kept = [ok(s.dispatch("runs.show", run_id=run["run_id"])).report for run in runs]
    said = [json.dumps(one, default=dict).replace("saved_{date}", "") for one in kept]
    assert len(said) > 6 and [one for one in said if "saved_" in one] == []
