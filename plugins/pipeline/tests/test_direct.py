"""Direct functions, `s.pipeline.<op>(table, ...)`: a step on an Arrow table the notebook holds.
They are the saved step's own SQL, so the rows are those a run gives, whatever is in the table;
they dispatch nothing, open no file, and say no value when they fail."""

from __future__ import annotations

import datetime as dt
import decimal
import inspect
import math
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

import duckdb
import pyarrow as pa
import pytest

from toft.api import Facade, Rows
from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Dispatcher
from toft.session import operations
from toft.testing import ctrl_c, tenant_command
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import Step
from toft_pipeline.facade import PipelineFacade
from toft_pipeline.ops import OPS, Check, Op, OpKind, register

from .conftest import real_session
from .running import orders
from .stepping import SECRET, both_refuse, refusal, same

NAN = math.nan


# -- what it gives -------------------------------------------------------------------------------


def test_a_filter_gives_the_matching_rows_as_an_arrow_table(lakes):
    got = lakes.pipeline.filter(pa.table({"a": [1, 2, 3], "b": ["x", "y", None]}), "a > 1")
    assert isinstance(got, pa.Table)
    assert got.to_pydict() == {"a": [2, 3], "b": ["y", None]}


def test_it_takes_a_record_batch_and_an_arg_by_its_name(lakes):
    batch = pa.record_batch({"a": [1, 2]})
    assert lakes.pipeline.filter(batch, expr="a > 1").to_pydict() == {"a": [2]}


HALF = "\ud800"  # one of the two characters an emoji is in UTF-16


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("fill_null", {"columns": {"b": HALF}}),
        ("fill_null", {"columns": {HALF: "x"}}),
        ("lookup", {"column": "b", "mapping": {HALF: "x"}}),
        ("lookup", {"column": "b", "mapping": {"x": HALF}}),
        ("sql", {"query": f"select '{HALF}' as a from input"}),
        ("map", {"columns": {"b": f"concat(b, '{HALF}')"}}),
        ("trim", {"columns": [HALF]}),
    ],
)
def test_text_that_is_not_unicode_is_refused_as_a_pipeline_refuses_it(lakes, op, args):
    direct, ran = both_refuse(lakes, pa.table({"b": ["x"]}), op, **args)
    assert (direct.code, ran.code) == ("INVALID_PARAMS", "INVALID_PIPELINE")
    for error in (direct, ran):
        assert "not Unicode (a lone surrogate)" in error.message and "cut in half" in error.hint


# -- the same rows as a run -----------------------------------------------------------------------

AT = [0, 1, -1, 1_700_000_000_123_456_789, None]
PLAIN = {
    "float": pa.array([NAN, -0.0, 0.0, math.inf, None]),
    "float32": pa.array([NAN, -0.0, 0.1, None], pa.float32()),
    "half": pa.array([1.5, NAN, -0.0, None], pa.float16()),
    "int": pa.array([1, -(2**63), None]),
    "uint64": pa.array([2**64 - 1, 0, None], pa.uint64()),
    "bool": pa.array([True, False, None]),
    "null": pa.nulls(3),
    "text": pa.array(["", "a", "ß" * 5000, None]),
    "large text": pa.array(["a", None], pa.large_string()),
    "text view": pa.array(["a", "b" * 40, None], pa.string_view()),
    "dictionary": pa.array(["b", "a", None, "b"]).dictionary_encode(),
    "dictionary of ints": pa.array([2, 1, None, 2]).dictionary_encode(),
    "binary": pa.array([b"\x00a", b"", None]),
    "fixed binary": pa.array([b"ab", None], pa.binary(2)),
    "decimal": pa.array([decimal.Decimal("1.10"), None], pa.decimal128(38, 2)),
    "small decimal": pa.array([decimal.Decimal("1.10"), None], pa.decimal32(5, 2)),
    "wide decimal": pa.array([decimal.Decimal("1.10"), None], pa.decimal256(50, 2)),
    "decimal256 of few digits": pa.array([decimal.Decimal("1.10"), None], pa.decimal256(20, 2)),
    "ns": pa.array(AT, pa.timestamp("ns")),
    "ns zoned": pa.array(AT, pa.timestamp("ns", "Europe/Paris")),
    "us zoned": pa.array([1, None], pa.timestamp("us", "America/New_York")),
    "ms": pa.array([1, -1, None], pa.timestamp("ms")),
    "s": pa.array([1, -1, None], pa.timestamp("s")),
    "s zoned": pa.array([1, None], pa.timestamp("s", "UTC")),
    "date": pa.array([dt.date(1, 1, 1), dt.date(2026, 3, 1), None]),
    "date64": pa.array([dt.date(2026, 3, 1), None], pa.date64()),
    "time": pa.array([1, None], pa.time32("s")),
    "time ns": pa.array([1001, None], pa.time64("ns")),
    "duration": pa.array([1, -1, None], pa.duration("s")),
    "uuid": pa.array([b"0" * 16, None], pa.uuid()),
    "json": pa.array(['{"a": 1}', None], pa.json_()),
    "bool8": pa.ExtensionArray.from_storage(pa.bool8(), pa.array([1, 0, None], pa.int8())),
    "list": pa.array([[1, None], [], None]),
    "large list": pa.array([[1, None], None], pa.large_list(pa.int64())),
    "fixed list": pa.array([[1, 2], None], pa.list_(pa.int64(), 2)),
    "list view": pa.array([[1, None], None], pa.list_view(pa.int64())),
    "struct": pa.array([{"x": NAN, "y": "a"}, {"x": None, "y": None}, None]),
    "map": pa.array([[("a", 1), ("b", None)], None], pa.map_(pa.string(), pa.int64())),
    "durations in a list": pa.array([[1, None], None], pa.list_(pa.duration("us"))),
    "halves in a struct": pa.array([{"x": 1.5}, None], pa.struct([("x", pa.float16())])),
    "dictionary in a list": pa.array(
        [["a", "b"], None], pa.list_(pa.dictionary(pa.int32(), pa.string()))
    ),
}


def of_every_type() -> pa.Table:
    """A table with a column of each type of `PLAIN`, the shorter ones ended with nulls."""
    rows = max(map(len, PLAIN.values()))
    ends = {kind: pa.nulls(rows - len(held), held.type) for kind, held in PLAIN.items()}
    columns = {k: pa.chunked_array([held, ends[k]], held.type) for k, held in PLAIN.items()}
    return pa.table({"n": range(rows), **columns})


@pytest.mark.parametrize("kind", PLAIN)
def test_a_column_of_any_type_comes_out_as_a_run_gives_it(lakes, kind):
    table = pa.table({"n": range(len(PLAIN[kind])), "c": PLAIN[kind]})
    same(lakes, table, "raw", sql="SELECT * FROM {0} WHERE n >= 0")
    same(lakes, table.slice(1), "raw", sql="SELECT * FROM {0}")
    same(lakes, table.schema.empty_table(), "raw", sql="SELECT * FROM {0}")


@pytest.mark.parametrize(
    "made",
    [
        "sum(n)",  # a HUGEINT, which a Parquet file has no type for
        "[sum(n)]",
        "{'a': sum(n), 'b': 'x'}",
        "map {'a': sum(n)}",
        "sum(n)::UHUGEINT",
        "avg(n)",
        "count(*)",
        "'a'::ENUM ('a', 'b')",
        "['a'::ENUM ('a', 'b')]",
        "[1, 2]::INTEGER[2]",
        "TIMESTAMP_S '2026-01-01 10:00:00'",
        "TIMESTAMP_MS '2026-01-01 10:00:00.123'",
        "TIMESTAMP_NS '2026-01-01 10:00:00.123456789'",
        "TIMESTAMPTZ '2026-01-01 10:00:00+02'",
        "TIME '10:00:00.000001'",
        "TIMETZ '10:00:00+01'",
        "'10'::BIT",
        "12345678901234567890123456789012345678901234567890::BIGNUM",
        "'00000000-0000-0000-0000-00000000000a'::UUID",
        """'{"a": 1}'::JSON""",
        "true",
        "[true, NULL]",
        "NULL",
        "1.5::DECIMAL(4, 1)",
        "sum(n::DECIMAL(10, 2))",
        "'a'::BLOB",
    ],
)
def test_what_sql_makes_comes_out_as_a_run_gives_it(lakes, made):
    table = pa.table({"n": [1, 2, 3]})
    same(lakes, table, "raw", sql=f"SELECT {made} AS c, max(n) AS n FROM {{0}}")


def test_a_decimal_of_more_digits_than_duckdb_has_is_the_double_a_run_reads(lakes):
    """Up to the 15 digits a DOUBLE holds. Arrow's own cast is off by one place far sooner."""
    context = decimal.Context(prec=60)
    held = [decimal.Decimal(97 ** (n % 7 + 1) * (-1) ** n * (n + 1)) for n in range(400)]
    held = [d.scaleb(-2, context) for d in held if len(d.as_tuple().digits) <= 15]
    assert len(held) > 300
    column = pa.array([*held, None], pa.decimal256(50, 2))
    pairs = pa.StructArray.from_arrays([column], ["x"])
    lists = pa.ListArray.from_arrays(pa.array(range(len(column) + 1), pa.int32()), column)
    table = pa.table({"c": column, "l": lists, "s": pairs})
    got = same(lakes, table, "raw", sql="SELECT * FROM {0}")
    assert got.column("c").to_pylist() == [*map(float, held), None]
    price = decimal.Decimal("8464189488.65")
    one = pa.table({"price": pa.array([price], pa.decimal256(50, 2))})
    assert same(lakes, one, "filter", expr="price == 8464189488.65").num_rows == 1


@pytest.mark.parametrize(
    "kind", [pa.list_(pa.int64(), 2), pa.decimal256(38, 2), pa.decimal256(39, 2), pa.float16()]
)
def test_sql_reads_a_column_as_the_type_it_has_in_a_run(lakes, kind):
    """What it makes of one may be the same whichever it reads, so it is asked which it is."""
    table = pa.table({"c": pa.array([None], kind)})
    got = same(lakes, table, "raw", sql="SELECT typeof(c) AS t FROM {0}")
    assert got.column("t").to_pylist()[0] in ("BIGINT[]", "DECIMAL(38,2)", "DOUBLE", "FLOAT")


def _ree(values: Any) -> pa.Array:
    return pa.RunEndEncodedArray.from_arrays(pa.array([1, 2], pa.int32()), values)


NO_FILE_HOLDS = {
    "decimal of negative scale": pa.array([1, 2], pa.decimal128(38, 0)).view(pa.decimal128(38, -2)),
    "interval": pa.array([(1, 2, 3), None], pa.month_day_nano_interval()),
    "union": pa.UnionArray.from_sparse(
        pa.array([0, 1], pa.int8()), [pa.array([1, 2]), pa.array(["a", "b"])]
    ),
    "run-end encoded": _ree(pa.array(["x", "y"])),
    "run-end encoded dictionary": _ree(pa.array(["x", "y"]).dictionary_encode()),
    "run-end encoded in a list": pa.ListArray.from_arrays(
        pa.array([0, 1, 2], pa.int32()), _ree(pa.array(["x", "y"]))
    ),
    "struct with no fields": pa.array([{}, None], pa.struct([])),
}


@pytest.mark.parametrize("kind", NO_FILE_HOLDS)
def test_a_column_no_file_holds_is_refused_by_name_as_in_a_run(lakes, kind):
    table = pa.table({"n": [1, 2], "odd": NO_FILE_HOLDS[kind]})
    direct, run = both_refuse(lakes, table, "filter", expr="n > 0")
    assert (direct.code, run.code) == ("COLUMN_NOT_READ", "VALUE_NOT_WRITTEN")
    for error in (direct, run):
        assert "`odd`" in error.message and "another type" in error.hint, error.hint


@pytest.mark.parametrize("values", [["b", "a"], [dt.date(2026, 3, 1), dt.date(2026, 3, 2)]])
def test_a_dictionary_of_any_values_comes_out_as_its_values(lakes, values):
    """Of dates, and of a dictionary too, which DuckDB alone reads as its indices."""
    once = pa.array(values).dictionary_encode()
    twice = pa.DictionaryArray.from_arrays(pa.array([1, 0, None], pa.int8()), once)
    table = pa.table({"n": [1, 2, 3], "c": twice, "l": pa.array([[1], [], None])})
    got = lakes.pipeline.filter(table, "n > 0")
    assert got.column("c").to_pylist() == [values[1], values[0], None]


@pytest.mark.parametrize(
    "made",
    [
        "INTERVAL '1 day'",
        "[INTERVAL '1 day']",
        "union_value(a := 1)",
        "1::VARIANT",
        "'POINT(1 1)'::GEOMETRY",
        "[TIMETZ '10:00:00+01']",
        "{'t': TIMETZ '10:00:00+01'}",
        "MAP {1: {'t': TIMETZ '10:00:00+01'}}",
        "{}",
        "[{}]",
    ],
)
def test_what_sql_makes_and_no_file_keeps_is_refused_as_in_a_run(lakes, made):
    """A run would write the first as 12 bytes and the third as a struct, without a word."""
    table = pa.table({"n": [1]})
    direct, run = both_refuse(lakes, table, "raw", sql=f'SELECT n, {made} AS "c""d" FROM {{0}}')
    for error in (direct, run):
        assert error.code == "COLUMN_NOT_WRITTEN" and '`c"d`' in error.message, error.message
        assert "::VARCHAR" in error.hint


def test_a_field_called_like_a_type_no_file_keeps_is_a_field(lakes):
    made = """{'INTERVAL': 1, 'a UNION(b"': 2} AS "VARIANT" """
    same(lakes, pa.table({"n": [1]}), "raw", sql=f"SELECT {made} FROM {{0}}")


@pytest.mark.parametrize(
    "expr",
    ["f > 1", "f != 5", "not (f == 5)", "f == 0", "f in (0, 5)", "is_null(f)", "not is_null(f)"],
)
def test_a_filter_keeps_the_rows_a_run_keeps(lakes, expr):
    held = [NAN, -0.0, 0.0, 5.0, None, math.inf]
    for kind in (pa.float64(), pa.float32()):
        table = pa.table({"id": range(6), "f": pa.array(held, kind)})
        same(lakes, table, "filter", expr=expr)


def test_a_filter_on_a_dictionary_a_date_or_a_zoned_moment(lakes):
    table = pa.table(
        {
            "status": pa.array(["new", None, "paid"]).dictionary_encode(),
            "at": pa.array(AT[1:4], pa.timestamp("ns", "Europe/Paris")),
            "price": pa.array([decimal.Decimal("1.10"), None, decimal.Decimal("2.5")]),
        }
    )
    assert same(lakes, table, "filter", expr="status == 'new'").num_rows == 1
    assert same(lakes, table, "filter", expr="at >= '1970-01-01T00:00:00Z'").num_rows == 2
    assert same(lakes, table, "filter", expr="price > 1.1").num_rows == 1


def test_the_rows_keep_their_order_over_chunks_and_threads(lakes):
    parts = [orders(50_000, start=n * 50_000) for n in range(6)]
    table = pa.concat_tables([*parts, orders(0)])
    assert table.column(0).num_chunks > 5
    got = same(lakes, table, "filter", expr="id >= 10")
    assert got.column("id").to_pylist() == list(range(10, 300_000))


def test_a_column_may_be_named_like_anything(lakes):
    """Like a variable, the view, a keyword, or nothing at all."""
    names = [":since", "$since", "input", "select", 'a "quoted" one', "é", "a\nb", " "]
    table = pa.table({name: [n, n + 1] for n, name in enumerate(names)})
    assert same(lakes, table, "raw", sql="SELECT * FROM {0}").column_names == names
    since = pa.table({"since": [1, 2]})
    assert same(lakes, since, "filter", expr="since > 1").to_pydict() == {"since": [2]}
    same(lakes, pa.table({"": [1], "a": [2]}), "raw", sql="SELECT * FROM {0}")


def test_two_columns_whose_names_differ_only_in_case_are_refused_as_in_a_run(lakes):
    """DuckDB would call the second `A_1`, without a word."""
    table = pa.table({"a": [1], "A": [2]})
    direct, run = both_refuse(lakes, table, "filter", expr="a > 0")
    assert (direct.code, run.code) == ("DUPLICATE_COLUMNS", "DUPLICATE_COLUMNS")
    assert "the table has two columns called `A`" in direct.message
    assert "its rows have two columns called `A`" in run.message
    made = both_refuse(lakes, pa.table({"a": [1]}), "raw", sql="SELECT a, a FROM {0}")
    for error in made:
        assert error.code == "DUPLICATE_COLUMNS" and "it makes two columns" in error.message


def test_two_fields_of_a_struct_with_one_name_are_refused_as_in_a_run(lakes):
    struct = pa.StructArray.from_arrays([pa.array([1]), pa.array([2])], ["a", "A"])
    held = pa.ListArray.from_arrays(pa.array([0, 1], pa.int32()), struct)
    for error in both_refuse(lakes, pa.table({"n": [1], "c": held}), "filter", expr="n > 0"):
        assert error.code == "DUPLICATE_COLUMNS"
        assert "a struct with two fields called `A`" in error.message


def test_a_column_with_no_name_beside_one_called_as_it_would_be_is_refused(lakes):
    """DuckDB calls the first `C0` as it reads the file, and then finds two."""
    table = pa.table([pa.array([1]), pa.array([2])], names=["", "C0"])
    for error in both_refuse(lakes, table, "raw", sql="SELECT * FROM {0}"):
        assert error.code == "DUPLICATE_COLUMNS" and "two columns called `C0`" in error.message
        assert "with no name" in error.hint


def test_a_name_with_a_nul_in_it_is_refused_by_its_place(lakes):
    """DuckDB ends an Arrow name there, so `a` and what follows would be `a`."""
    table = pa.table({"n": [1], "a\0b": [2]})
    for error in both_refuse(lakes, table, "filter", expr="n > 0"):
        assert error.code == "COLUMN_NOT_READ" and "column 2" in error.message
        assert "\0" not in error.message and "Rename" in error.hint


def test_a_map_with_one_key_twice_is_refused_with_words_that_help(lakes):
    """DuckDB takes one from a file, and none from memory."""
    pairs = pa.array([[("a", 1), ("a", 2)]], pa.map_(pa.string(), pa.int64()))
    error = refusal(lambda: lakes.pipeline.filter(pa.table({"n": [1], "m": pairs}), "n > 0"))
    assert error.code == "COLUMN_NOT_READ" and "a map with one key twice" in error.message
    assert "pipeline" in error.hint


def test_a_table_with_no_columns_has_nothing_to_shape(lakes):
    assert refusal(lambda: lakes.pipeline.raw(pa.table({}), sql="SELECT 1 AS a")).code == (
        "INVALID_PARAMS"
    )


# -- it dispatches nothing, and opens nothing --------------------------------------------------


def test_it_dispatches_nothing_and_records_no_run(lakes, monkeypatch):
    before = lakes.dispatch("runs.list", limit=100).raise_for_error().report["runs"]
    called = []
    with monkeypatch.context() as watched:
        watched.setattr(Dispatcher, "dispatch", lambda *a, **k: called.append(a))
        watched.setattr(subprocess, "Popen", lambda *a, **k: called.append(a))
        lakes.pipeline.filter(orders(3), "id > 1")
    assert called == []
    after = lakes.dispatch("runs.list", limit=100).raise_for_error().report["runs"]
    assert [r["run_id"] for r in after if r["operation"] != "runs.list"] == [
        r["run_id"] for r in before if r["operation"] != "runs.list"
    ]


IMPORTS = """
import sys
import toft
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig

drivers = ("duckdb", "pyarrow", "deltalake")
with toft.init(vault=VaultConfig(secret_store=MemorySecrets())):
    f = toft.pipeline.filter
    print(dir(toft.pipeline), f.__doc__, toft.pipeline)
    toft.pipeline.Pipeline("p", [toft.pipeline.lake("a.b"), f("x > 1")])
    assert not [d for d in drivers if d in sys.modules], sys.modules.keys() & set(drivers)
    import pyarrow as pa
    print(f(pa.table({"x": [1, 2]}), "x > 1").to_pydict())
    assert "duckdb" in sys.modules and "deltalake" not in sys.modules
"""


def test_the_facade_imports_no_duckdb_until_one_runs(tmp_path):
    """In a session as a notebook opens it, with the pipeline module as main registers it."""
    tenant_command("tenant.create", name="t")
    done = subprocess.run(
        [sys.executable, "-c", IMPORTS], capture_output=True, text=True, cwd=tmp_path
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith("{'x': [2]}\n")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_text('{file}')",
        "SELECT * FROM read_text('own.txt')",
        "SELECT * FROM '{file}'",
        "SELECT * FROM glob('{folder}/*')",
        "SELECT * FROM read_text('~/own.txt')",
        "SELECT getenv('TOFT_SECRET_PROBE') AS a",
        "SELECT * FROM table_of_mine",
        "COPY (SELECT 1) TO '{folder}/new.txt'",
        "SET lock_configuration = false",
        "SELECT 1 AS a; SELECT 2 AS a",
        "SELECT 1 AS a) TO 'x' (FORMAT csv); --",
    ],
)
def test_its_sql_reaches_its_tables_and_nothing_else(lakes, tmp_path, monkeypatch, sql):
    folder = tmp_path / "own"
    folder.mkdir()
    (folder / "own.txt").write_text(SECRET, encoding="utf-8")
    monkeypatch.chdir(folder)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setenv("TOFT_SECRET_PROBE", SECRET)
    table_of_mine = pa.table({"a": [SECRET]})  # noqa: F841 (a Python variable is no table)
    text = sql.format(file=(folder / "own.txt").as_posix(), folder=folder.as_posix())
    error = refusal(lambda: lakes.pipeline.raw(orders(1), sql=text))
    assert error.code in ("SQL_ERROR", "SQL_SANDBOX_REFUSED", "READ_ONLY_SQL")
    assert [p.name for p in folder.iterdir()] == ["own.txt"]


# -- when it fails ---------------------------------------------------------------------------------


def test_its_errors_hold_no_value_and_no_literal(lakes):
    table = pa.table({"note": ["1", SECRET], "n": [1, 2]})
    for sql in (
        "SELECT note::INT AS a FROM {0}",
        f"SELECT nope FROM {{0}} WHERE note = '{SECRET}'",
        f"SELECT '{SECRET}'::DATE AS a FROM {{0}}",
    ):
        assert refusal(lambda sql=sql: lakes.pipeline.raw(table, sql=sql)).code == "SQL_ERROR"
    error = refusal(lambda: lakes.pipeline.filter(table, f"nope == '{SECRET}'"))
    assert error.code == "EXPRESSION_INVALID" and "pipeline.filter: `expr`: 'nope'" in error.message
    assert error.__notes__ == [f"hint: {error.hint}"]  # as a notebook's traceback shows it


def test_a_value_that_fails_late_fails_safely(lakes):
    """DuckDB has given rows by then, so its error comes through Arrow."""
    table = pa.table({"note": ["1"] * 300_000 + [SECRET]})
    error = refusal(lambda: lakes.pipeline.raw(table, sql="SELECT note::INT AS a FROM {0}"))
    assert error.code == "SQL_ERROR" and "Conversion" in error.message


def test_a_column_a_file_could_not_hold_is_refused_without_its_value(lakes):
    far = pa.table({"at": pa.array([2**62], pa.timestamp("s"))})
    error = refusal(lambda: lakes.pipeline.raw(far, sql="SELECT * FROM {0}"))
    assert error.code == "COLUMN_NOT_READ" and str(2**62) not in str(error)
    seconds = pa.array([[1, 2], [5]], pa.list_view(pa.duration("s")))
    assert refusal(lambda: lakes.pipeline.raw(pa.table({"a": seconds}), sql="SELECT 1")).hint


def test_a_column_duckdb_can_t_take_is_refused_by_name(lakes):
    """Not with DuckDB's own exception, which no `except HandlerError` catches."""
    kinds, places = pa.array([0, 1], pa.int8()), pa.array([0, 0], pa.int32())
    either = pa.UnionArray.from_dense(kinds, places, [pa.array([1]), pa.array(["a"])])
    table = pa.table({"n": [1, 2], "either": either})
    error = refusal(lambda: lakes.pipeline.filter(table, "n > 0"))
    assert error.code == "COLUMN_NOT_READ" and "`either`" in error.message and error.hint


def test_ctrl_c_stops_it(lakes):
    def working() -> list[threading.Thread]:
        return [t for t in threading.enumerate() if t.name == "toft-duckdb"]

    sql = "SELECT i FROM range(100000000000) t(i) WHERE i % 1000003 = 7"
    with ctrl_c(lambda: bool(working())) as stopped:
        lakes.pipeline.raw(orders(1), sql=sql)
    assert stopped.after < 15  # seconds, on a loaded machine
    for thread in working():  # told to end, by a press that came before anyone could wait for it
        thread.join(10)
    assert working() == []
    assert lakes.pipeline.filter(orders(3), "id > 1").num_rows == 1


def test_duckdb_is_opened_on_a_thread_of_its_own(lakes, monkeypatch):
    """It runs Python as it begins, and a Ctrl-C raised in that is dropped."""
    real, on = duckdb.connect, []

    def connect(*args: Any, **kwargs: Any) -> Any:
        on.append(threading.current_thread().name)
        return real(*args, **kwargs)

    monkeypatch.setattr(duckdb, "connect", connect)
    assert lakes.pipeline.filter(orders(3), "id > 1").num_rows == 1
    assert on == ["toft-duckdb"]


def test_it_takes_the_memory_the_session_s_config_gives_it(lakes):
    """It has nowhere to spill, so what does not fit fails, and the hint says what to do."""
    lakes.close()
    wide = pa.table({"i": range(300_000), "t": [f"{n:0800}" for n in range(300_000)]})
    sql = "SELECT * FROM {0} ORDER BY t DESC, i"
    with real_session(pipeline=PipelineConfig(memory_bytes=128 * 2**20, threads=1)) as small:
        error = refusal(lambda: small.pipeline.raw(wide, sql=sql))
        assert error.code == "SQL_ERROR" and "PipelineConfig(memory_bytes=N)" in error.hint
    with real_session() as usual:
        assert usual.pipeline.raw(wide, sql=sql).num_rows == 300_000


def test_it_takes_the_threads_the_session_s_config_gives_it(lakes):
    lakes.close()
    with real_session(pipeline=PipelineConfig(threads=1)) as one:
        sql = "SELECT current_setting('threads') AS n FROM {0}"
        assert one.pipeline.raw(orders(1), sql=sql).column("n").to_pylist() == [1]


# -- how it is called ------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class DoubledArgs(Params):
    """Keep the rows whose number, twice over, is at most a limit."""

    column: str
    note: str = "x"
    most: int


@dataclass(frozen=True, kw_only=True)
class RulesArgs(Params):
    """Test the rows against rules."""

    column: str


def _tested(args: RulesArgs) -> Check:
    return Check(({"type": "not_null", "column": args.column}, {"type": "row_count", "min": 1}), 5)


def _doubled(args: DoubledArgs, inputs: Any, kinds: Any) -> Compiled:
    return Compiled(f'SELECT * FROM {inputs[0].view} WHERE "{args.column}" * 2 <= {args.most}')


def test_an_op_registered_later_has_a_direct_function_with_a_signature_and_help(lakes):
    assert not hasattr(lakes.pipeline, "doubled")
    register(Op("doubled", OpKind.SQL, DoubledArgs, select=_doubled))
    doubled = lakes.pipeline.doubled
    assert str(inspect.signature(doubled)) == (
        "(table: 'pyarrow.Table', /, column: str, most: int, note: str = 'x') -> 'pyarrow.Table'"
    )
    assert doubled.__name__ == "doubled" and "doubled" in dir(lakes.pipeline)
    assert doubled.__doc__.startswith("Keep the rows whose number, twice over, is at most a limit.")
    assert "    note: - (default: 'x')" in doubled.__doc__
    assert "  doubled(table: 'pyarrow.Table', /, column: str" in repr(lakes.pipeline)
    assert doubled.__doc__.count("returns an Arrow table") == 1
    table = pa.table({"n": [1, 2, 3]})
    same(lakes, table, "doubled", column="n", most=4)
    assert doubled(table, "n", 4).to_pydict() == {"n": [1, 2]}  # those it needs come first


def test_a_check_gives_its_findings_and_no_table(lakes):
    register(Op("tested", OpKind.CHECK, RulesArgs, check=_tested))
    signature = inspect.signature(lakes.pipeline.tested)
    assert signature.return_annotation == "toft.api.rows.Rows"
    table = pa.table({"a": [1, None, None]})
    found = lakes.pipeline.tested(table, "a")
    nulls, count = found
    assert (nulls["type"], nulls["passed"], nulls["violations"]) == ("not_null", False, 2)
    assert nulls["sample"] == [{"a": None}, {"a": None}] and count["passed"]


def test_a_check_s_findings_are_shown_as_dataset_check_shows_its_own(lakes):
    register(Op("tested", OpKind.CHECK, RulesArgs, check=_tested))
    found = lakes.pipeline.tested(pa.table({"a": [1, 2]}), "a")
    (check,) = (o for o in operations() if o.name == "dataset.check")
    assert type(found) is Rows and found.columns == dict(check.tables["verdicts"])
    assert found.to_arrow().column("passed").to_pylist() == [True, True]
    assert found.to_arrow().schema.field("detail").type == pa.string()  # though none has one
    assert "<th>violations</th>" in found._repr_html_() and "2:row_count" in repr(found)


def test_an_op_on_several_tables_takes_them_first(lakes):
    stack = lakes.pipeline.stack
    assert str(inspect.signature(stack)) == "(*tables: 'pyarrow.Table') -> 'pyarrow.Table'"
    one, two = pa.table({"a": [1]}), pa.table({"a": [2]})
    assert stack(one, two, one).to_pydict() == {"a": [1, 2, 1]}
    register(Op("pair", OpKind.SQL, RulesArgs, min_inputs=2, max_inputs=2, select=_paired))
    assert str(inspect.signature(lakes.pipeline.pair)).startswith("(table_1: 'pyarrow.Table', ")
    assert lakes.pipeline.pair(one, two, "a").to_pydict() == {"a": [1], "b": [2]}
    assert "2 inputs, and was given 1" in refusal(lambda: lakes.pipeline.pair(one, "a")).message


class Batch:
    """Rows as Arrow's PyCapsule interface gives a single batch, and no stream."""

    def __arrow_c_array__(self, requested_schema: Any = None) -> Any:
        raise NotImplementedError


@dataclass(frozen=True, kw_only=True)
class NamedArgs(Params):
    """Args called as what an op works on is."""

    table: str
    tables: int = 1
    handles: int = 2


def test_an_op_s_own_arg_may_be_called_table_or_handles(lakes):
    """Python would refuse a signature with one name twice, and so would its help."""

    def named(args: NamedArgs, inputs: Any, kinds: Any) -> Compiled:
        return Compiled(f"SELECT '{args.table}' AS t, {args.handles} AS h FROM {inputs[0].view}")

    pl, one = lakes.pipeline, pa.table({"a": [1]})
    register(Op("odd", OpKind.SQL, NamedArgs, select=named))
    register(Op("odds", OpKind.SQL, NamedArgs, max_inputs=None, select=named))
    assert list(inspect.signature(pl.odd).parameters) == ["table_", "table", "tables", "handles"]
    assert list(inspect.signature(pl.odds).parameters)[0] == "tables_"
    assert list(inspect.signature(pl.Pipeline("x").odds).parameters)[0] == "handles_"
    for op in (pl.odd, pl.odds):
        assert op(one, "b", handles=3).to_pydict() == {"t": ["b"], "h": [3]}
    assert "Call it so: odd(table_, table, tables=..., handles=...)" in (
        refusal(lambda: pl.odd(one, "a", 1, 2, 3)).hint
    )


def test_an_op_s_columns_are_asked_as_when_a_pipeline_is_saved(lakes):
    """What it refuses there, such as a column that is not one, is refused here in its words."""

    def columns(args: RulesArgs, inputs: tuple[Any, ...]) -> Any:
        (known,) = inputs
        if args.column not in known:
            raise HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", "no such one", "Fix.")
        return known

    op = Op("kept", OpKind.SQL, RulesArgs, columns=columns, select=lambda a, i, k: _all(i))
    register(op)
    table = pa.table({"a": [1]})
    assert lakes.pipeline.kept(table, "a").num_rows == 1
    assert "no such one" in refusal(lambda: lakes.pipeline.kept(table, "b")).message


def _all(inputs: Any) -> Compiled:
    return Compiled(f"SELECT * FROM {inputs[0].view}")


def _paired(args: RulesArgs, inputs: Any, kinds: Any) -> Compiled:
    left, right = (f'(SELECT "{args.column}" FROM {given.view})' for given in inputs)
    return Compiled(f"SELECT {left} AS a, {right} AS b")


def test_without_a_table_it_is_a_step_for_a_pipeline(lakes):
    """A source and a write always are: each works by an operation only a run may call for it."""
    pl = lakes.pipeline
    assert pl.lake("sales.orders") == Step(op="lake", args={"table": "sales.orders"})
    assert pl.filter("a > 1", id="big") == Step(op="filter", args={"expr": "a > 1"}, id="big")
    assert inspect.signature(pl.lake).return_annotation is Step
    assert list(inspect.signature(pl.write).parameters) == ["table", "mode", "keys", "id"]
    t = orders(1)
    for call, operation, step in (
        (lambda: pl.write(t, "sales.x"), "toft.dataset.write", "write(table, mode=..., keys=...)"),
        (lambda: pl.write(t), "toft.dataset.write", "write(table, mode=..., keys=...)"),
        (lambda: pl.write("sales.x", t), "toft.dataset.write", "write(table, mode=..., keys=...)"),
        (lambda: pl.write(table=t), "toft.dataset.write", "write(table, mode=..., keys=...)"),
        (lambda: pl.lake(t, "sales.x"), "toft.dataset.fetch_all", "lake(table)"),
        (lambda: pl.lake(t), "toft.dataset.fetch_all", "lake(table)"),
    ):
        error = refusal(call)
        assert error.code == "INVALID_PARAMS", error
        assert operation in error.hint and step in error.hint, error.hint


def test_a_slice_of_a_table_is_the_rows_and_columns_it_cuts(lakes):
    """With their own names, as nothing is kept under the slice's."""
    pl = lakes.pipeline
    rows = pa.table({"id": [3, 1, 3, None, 2], "n": [1, 2, 1, 4, 5]})
    assert pl.slice(rows, "ids", columns=["id"]).to_pydict() == {"id": [3, 1, 2]}
    assert pl.slice(rows, "t", where="n > 1", offset=1, length=1).to_pydict() == {
        "id": [None],
        "n": [4],
    }
    assert pl.slice(rows, "t").num_rows == 4 and pl.slice(rows, "t", distinct=False).equals(rows)
    for where, said in (("n > 1", "the slice has 3 rows"), ("n > 9", "no row with a value")):
        error = refusal(lambda w=where: pl.slice(rows, "top", columns=["n"], where=w, scalar=True))
        assert error.code == "NOT_ONE_VALUE" and said in error.message
        assert "p.run(" not in error.hint  # there is no run to give one
    top = pl.slice(rows, "top", columns=["n"], where="n > 4", scalar=True)
    assert top.to_pydict() == {"n": [5]}


@pytest.mark.parametrize(
    ("call", "said", "fix"),
    [
        (lambda pl, t: pl.slice(t, "ids", from_="a.b"), "rows to take and a lake", "`from_`"),
        (lambda pl, t: pl.slice(t, "ids", where="id in :few"), "variable `few`", "vars="),
        (lambda pl, t: pl.slice(t, "ids", columns=["idd"]), "column 1 of", "`id`"),
        (lambda pl, t: pl.slice(t, "i-d"), "`name` breaks the rule", "starts with a letter"),
        (lambda pl, t: pl.slice(t, "ids", length=-1), "`length` is less than 0", "0 or more"),
        (lambda pl, t: pl.slice(t, "top", scalar=True), "`scalar` is for one value", "columns=["),
        (lambda pl, t: pl.slice(t, "ids", columns=["id", "id"]), "the same one", "once"),
        (lambda pl, t: pl.var(t, 1), "it takes no table", "var(name, value)"),
        (lambda pl, t: pl.var("least", t), "it takes no table", "var(name, value)"),
        (lambda pl, t: pl.var("least"), "missing required parameter `value`", "`value`"),
    ],
)
def test_a_wrong_slice_or_constant_says_how_it_should_be(lakes, call, said, fix):
    error = refusal(lambda: call(lakes.pipeline, orders(2)))
    assert error.code == "INVALID_PARAMS" and said in error.message, error.message
    assert fix in error.hint, error.hint


def test_every_source_and_write_names_its_operation_to_who_gives_it_a_table(lakes):
    """Whatever its args are: the op is asked for its operation with none of them."""
    for op in [op for op in OPS.values() if op.call is not None]:
        error = refusal(lambda op=op: getattr(lakes.pipeline, op.name)(orders(1)))
        assert re.search(r"toft\.\w+\.\w+", error.hint), op.name


@pytest.mark.parametrize(
    ("call", "said"),
    [
        (lambda pl, t: pl.filter(t), "missing required parameter `expr`"),
        (lambda pl, t: pl.filter(), "missing required parameter `expr`"),
        (lambda pl, t: pl.filter(t, "id > 1", exp="x"), "unknown parameter `exp`"),
        (lambda pl, t: pl.filter(t, "id > 1", "id > 2"), "1 arg at most, and was given 2"),
        (lambda pl, t: pl.filter(t, "id > 1", expr="id > 2"), "`expr` was given twice"),
        (lambda pl, t: pl.filter(t, 5), "`expr`"),
        (lambda pl, t: pl.filter("id > 1", t), "comes after an arg"),
        (lambda pl, t: pl.filter(expr=t), "comes after an arg"),
        (lambda pl, t: pl.filter(t, t, "id > 1"), "1 input, and was given 2"),
        (lambda pl, t: pl.filter(t.to_reader(), "id > 1"), "input 1 is a RecordBatchReader"),
        (lambda pl, t: pl.filter(t, "id > 1", id="big"), "`id` names a step"),
        (lambda pl, t: pl.filter(t, "id > :since"), "the variable `since`"),
        (lambda pl, t: pl.later(t), "not run it yet"),
    ],
)
def test_a_call_that_is_wrong_says_how_it_should_be(lakes, call, said):
    error = refusal(lambda: call(lakes.pipeline, orders(2)))
    assert said in error.message and error.hint, error.message


@pytest.mark.parametrize(
    ("call", "said", "fix"),
    [
        (lambda pl, t: pl.filter(None, "a > 1"), "input 1 is None", "a call that returns nothing"),
        (lambda pl, t: pl.filter({"a": [1]}, "a > 1"), "input 1 is a dict", "pyarrow.table(data)"),
        (lambda pl, t: pl.filter({"a": [1]}, expr="a > 1"), "input 1 is a dict", "pyarrow.table("),
        (lambda pl, t: pl.filter([{"a": 1}], "a > 1"), "input 1 is a list", "Table.from_pylist("),
        (lambda pl, t: pl.filter("a.b", "a > 1"), "input 1 is text", "fetch_all(table='a.b')"),
        (
            lambda pl, t: pl.stack([t, t]),
            "input 1 is a list",
            "one by one: stack(table_1, table_2, ...).",
        ),
        (
            lambda pl, t: pl.raw([t, t], sql="x"),
            "input 1 is a list",
            "one by one: raw(table_1, table_2, ..., sql).",
        ),
        (lambda pl, t: pl.stack(t, None), "input 2 is None", "a call that returns nothing"),
        (lambda pl, t: pl.filter(pl.Pipeline("p"), "a"), "input 1 is a Pipeline", "own method"),
        (lambda pl, t: pl.filter(pl.Pipeline("p").lake("a.b"), "a"), "is a Handle", "own method"),
        (lambda pl, t: pl.filter(t, "id > 1", 2), "1 arg at most", "so: filter(table, expr)."),
        (lambda pl, t: pl.filter("a", t), "comes after an arg", "first: filter(table, expr)."),
        (lambda pl, t: pl.stack(t, n=1), "unknown parameter `n`", "Remove `n`"),
    ],
)
def test_what_is_no_table_is_named_with_the_way_to_one(lakes, call, said, fix):
    """The same is said of what only another library calls a table (`Batch`)."""
    assert "input 1 is a Batch" in refusal(lambda: lakes.pipeline.filter(Batch())).message
    error = refusal(lambda: call(lakes.pipeline, orders(2)))
    assert error.code == "INVALID_PARAMS" and said in error.message, error.message
    assert fix.replace("a.b", "sales.orders") in error.hint, error.hint


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("filtr", "filter"),
        ("fliter", "filter"),
        ("Pipline", "Pipeline"),
        ("pipeline", "Pipeline"),
        ("lod", "load"),
        ("sav", "save"),
    ],
)
def test_a_name_that_is_nothing_gets_the_closest_one(lakes, typed, meant):
    with pytest.raises(AttributeError) as e:
        getattr(lakes.pipeline, typed)
    said = str(e.value)
    assert f"Did you mean `{meant}`?" in said and said.count("Did you mean") == 1
    assert "Pipeline, add, " in said and ", diff, " in said  # each op, and each operation


def test_before_there_is_an_operation_a_name_says_what_there_is(tmp_path):
    """`load` works through one, and says so in the end; nothing says `Operations: .`"""
    face = PipelineFacade(Facade("pipeline", (), lambda *a, **k: None))
    for name in ("save", "lod"):
        with pytest.raises(AttributeError) as e:
            getattr(face, name)
        assert ": ." not in str(e.value) and "Pipeline, add, " in str(e.value)
    with pytest.raises(AttributeError) as e:
        face.load("x")
    assert str(e.value) == "pipeline has no operation 'load'."


def test_its_text_begins_with_pipeline_and_says_what_works_on_a_table(lakes):
    shown = repr(lakes.pipeline).splitlines()
    assert shown[0] == "pipeline:"
    assert shown[1].startswith("  Pipeline(name: ") and shown[2].startswith("  load(name: ")
    names = [re.match(r"  (\w+)\(", line) for line in shown]
    listed = [m[1] for m in names if m]
    # each once, but for the one name that is an operation and a step
    assert sorted(listed) == sorted([*{*dir(lakes.pipeline)}, "rename"])
    on_a_table = shown.index("on an Arrow table you hold, or without one a step for a pipeline:")
    alone = shown.index("steps for a pipeline alone:")
    place = {name: next(i for i, m in enumerate(names) if m and m[1] == name) for name in listed}
    assert on_a_table < place["filter"] < alone and place["save"] < on_a_table
    assert place["lake"] > alone and place["write"] > alone
    assert on_a_table < place["slice"] < alone < place["var"]


def test_a_calculation_that_fails_says_where_and_no_value(lakes):
    """As the saved step says it: which arg, and what to write instead."""
    table = pa.table({"a": [7_654_321, 2], "b": [0, 1], "big": [2**63 - 1, 1]})
    for expr, code, said in (
        ("a / b > 1", "DIVISION_BY_ZERO", "`expr`: a division by zero"),
        ("big + a > 1", "NUMBER_OVERFLOW", "`expr`: a result is too large for its type"),
    ):
        for error in both_refuse(lakes, table, "filter", expr=expr):
            assert error.code == code and error.message.endswith(said) and error.hint
            assert "7654321" not in error.message + error.hint
    same(lakes, table, "filter", expr="a - b * 2 >= 0 and a / (b + 1) > 1")
