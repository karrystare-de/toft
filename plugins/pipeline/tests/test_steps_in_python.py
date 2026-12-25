"""A step in Python (`Op.batches`), as the runner and a direct function run it: a few of its input's
rows at a time, with every column as an SQL step has it, and nothing left of one that is stopped.
Its op here gives its input's rows as they came, and does what a test says after a batch."""

from __future__ import annotations

import datetime as dt
import decimal
import signal
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch.values import temp_scope
from toft.testing import ctrl_c_at
from toft_pipeline.ops import Input, Op, OpKind, Reshaped, Unread, file_name, register
from toft_pipeline.types.duckdb import batches, engine

from .conftest import ok, refused
from .running import Look, Numbers, orders, run, run_over
from .stepping import SECRET, both_refuse, same, shown
from .test_direct import of_every_type
from .test_runner_failures import nothing_left

LAKE = ("lake", {"table": "sales.orders"})


@dataclass(frozen=True, kw_only=True)
class EchoArgs(Params):
    """How many of its rows it says it could not read."""

    missed: int = 0


class Echo:
    """What the op was given, and what it does once it gave a batch on."""

    kinds: ClassVar[list[dict[str, str]]] = []  # its input's columns
    rows: ClassVar[list[int]] = []  # of each batch
    after: ClassVar[Callable[[int], None] | None] = None  # told how many batches there were


def _echo(args: EchoArgs, rows: Input, held: pa.RecordBatchReader) -> Reshaped:
    Echo.kinds.append(dict(rows.columns))

    def given() -> Iterator[pa.RecordBatch]:
        for batch in held:
            Echo.rows.append(batch.num_rows)
            yield batch
            if Echo.after is not None:
                Echo.after(len(Echo.rows))

    missed = Unread("fake_text", args.missed, "with text that is no text: null", "Look at them.")
    return Reshaped(held.schema, given(), lambda: (missed,))


@pytest.fixture(autouse=True)
def echo() -> Iterator[None]:
    register(Op("echo", OpKind.PYTHON, EchoArgs, batches=_echo))
    yield
    Echo.kinds.clear()
    Echo.rows.clear()
    Echo.after = None


# -- its rows -----------------------------------------------------------------------------------


def test_a_run_says_of_its_step_what_it_says_of_an_sql_step(lakes):
    report = ok(run(lakes, LAKE, ("echo", {}), ("filter", {"expr": "id > 3"}), ("look", {})))
    lake, step = report["steps"][:2]
    assert (step["id"], step["op"], step["rows"]) == ("s2", "echo", 6)
    assert step["columns"] == lake["columns"] == Echo.kinds[0] and step["seconds"] >= 0
    assert step["error"] is None
    assert [row["id"] for row in Look.seen[-1].rows] == [4, 5]


def test_a_column_of_any_type_goes_through_as_through_an_sql_step(lakes):
    table = of_every_type()
    every = ("raw", {"sql": "SELECT * FROM {0}"})
    made = same(lakes, table, "echo")
    assert shown(made) == shown(lakes.pipeline.raw(table, **every[1]))
    # and an SQL step after it reads the same columns as one after the source
    assert shown(run_over(lakes, table, ("echo", {}), every)) == shown(made)
    same(lakes, table.schema.empty_table(), "echo")


def test_a_decimal_of_more_digits_than_duckdb_has_is_the_nearest_double(lakes):
    """Arrow's own cast is one place off for these."""
    prices = [decimal.Decimal("8464189488.65"), decimal.Decimal("-1.1"), None]
    table = pa.table({"price": pa.array(prices, pa.decimal256(50, 2))})
    assert same(lakes, table, "echo")["price"].to_pylist() == [8464189488.65, -1.1, None]


def test_a_time_with_a_time_zone_that_a_step_before_made_goes_through(lakes):
    """As the time in UTC, which is what a file has of it and a direct function gives."""
    made = ("sql", {"query": "SELECT id, TIMETZ '10:00:00+01' AS at FROM input"})
    args = {"column": "body", "path": "/a", "out": "x"}
    for kind, given in (("echo", {}), ("xml_get", args)):
        query = made[1]["query"].replace("id", "id, '<a>1</a>' AS body")
        ok(run(lakes, LAKE, ("sql", {"query": query}), (kind, given), ("look", {})))
        assert Look.seen[-1].rows[0]["at"] == dt.time(9)
        table = lakes.pipeline.sql(orders(6), query=query)
        assert getattr(lakes.pipeline, kind)(table, **given)["at"].to_pylist() == [dt.time(9)] * 6


def test_a_value_its_type_has_no_room_for_names_the_column_and_its_type(lakes):
    """DuckDB reads the milliseconds as microseconds, and these are too many."""
    table = pa.table({"n": [1], "at": pa.array([2**61], pa.timestamp("ms"))})
    direct, ran = both_refuse(lakes, table, "echo")
    assert direct.code == ran.code == "COLUMN_NOT_READ"
    assert ran.message == (
        "step `over` (echo): a value in the column `at` can't be read as the TIMESTAMP that it is "
        "in a pipeline"
    )
    assert "`drop`" in ran.hint and str(2**61) not in ran.message + ran.hint


def test_it_gets_ten_thousand_rows_at_a_time_and_fewer_wide_ones(lakes):
    many = pa.table({"n": range(25_000)})
    assert same(lakes, many, "echo").num_rows == 25_000
    assert Echo.rows[-3:] == [10_000, 10_000, 5_000]  # of the run, and before them the direct one's
    assert max(Echo.rows) == 10_000 and sum(Echo.rows) == 50_000
    Echo.rows.clear()
    wide = pa.table({"n": range(48), "note": [f"{n:0{2**20}}" for n in range(48)]})
    assert run_over(lakes, wide, ("echo", {})).equals(wide)
    assert max(Echo.rows) <= 18 and sum(Echo.rows) == 48


def test_its_file_has_row_groups_a_reader_can_hold(lakes):
    groups: list[tuple[int, int]] = []

    def look(folder: Path) -> None:
        with pq.ParquetFile(folder / "s2.parquet") as file:
            meta = file.metadata
            rows = [meta.row_group(n).num_rows for n in range(meta.num_row_groups)]
            groups.append((min(rows), max(rows)))

    Look.act = look
    for table in (
        pa.table({"n": range(300_000)}),
        pa.table({"n": range(48), "note": [f"{n:0{2**20}}" for n in range(48)]}),
    ):
        Numbers.held = (table,)
        ok(run(lakes, ("numbers", {"n": 1}), ("echo", {}), ("look", {})))
    assert groups[0] == (60_000, 120_000)  # what is left, and one full of batches
    assert groups[1][1] <= 36


def test_a_dry_run_shows_its_first_rows(lakes):
    res = run(lakes, LAKE, ("echo", {}), dry_run=True).raise_for_error()
    assert [row["id"] for row in res.report["samples"]["s2"]] == [0, 1, 2, 3, 4]


# -- what it could not read ---------------------------------------------------------------------


def test_what_it_could_not_read_is_a_finding_of_the_step_and_a_warning(lakes):
    res = run(lakes, LAKE, ("echo", {"missed": 1}), ("look", {})).raise_for_error()
    (warning,) = (w for w in res.warnings if w.code == "TEXT_NOT_READ")
    assert warning.message == "step `s2` (echo): 1 row with text that is no text: null"
    assert warning.hint == "Look at them."
    assert res.report["steps"][1]["findings"] == [
        {"rule": 1, "type": "fake_text", "level": "warn", "violations": 1}
    ]
    with pytest.warns(UserWarning, match=r"^TEXT_NOT_READ: pipeline\.echo: 2 rows with") as told:
        lakes.pipeline.echo(orders(3), missed=2)
    assert told[0].filename == __file__


# -- one that does not reach its end ------------------------------------------------------------


@pytest.fixture
def files(tmp_path: Path) -> Iterator[tuple[engine.StepFiles, Path]]:
    """The step files of a run with one source, `s1`, of 25,000 rows; and their folder."""
    folder = temp_scope(str(tmp_path / "run"), writable=True)
    (tmp_path / "run").mkdir()
    pq.write_table(pa.table({"n": range(25_000)}), tmp_path / "run" / file_name("s1"))
    with engine.opened(folder, memory_bytes=2**28, threads=1) as held:
        held.show("s1", file_name("s1"))
        yield held, tmp_path / "run"


def fails(error: BaseException) -> Callable[[int], None]:
    def at(batch: int) -> None:
        if batch == 2:
            raise error

    return at


@pytest.mark.parametrize("error", [KeyboardInterrupt(), RuntimeError(SECRET)])
def test_a_file_half_written_is_not_left(files, error):
    held, folder = files
    before = sorted(p.name for p in folder.iterdir())
    Echo.after = fails(error)
    with pytest.raises(type(error)):
        batches.in_files(
            held, "s1", "s2.parquet", lambda rows: _echo(EchoArgs(), Input("", {}), rows)
        )
    assert sorted(p.name for p in folder.iterdir()) == before
    Echo.after = None
    count, _ = batches.in_files(
        held, "s1", "s2.parquet", lambda rows: _echo(EchoArgs(), Input("", {}), rows)
    )
    assert count == 25_000 and (folder / "s2.parquet").is_file()


def test_ctrl_c_stops_it_between_two_batches_and_the_run_is_cancelled(lakes):
    Numbers.held = (pa.table({"n": range(100_000)}),)
    pressed: list[int] = []

    def press(batch: int) -> None:
        if batch == 3:
            pressed.append(batch)
            signal.raise_signal(signal.SIGINT)

    Echo.after = press
    with ctrl_c_at(lambda: bool(pressed)) as got:
        run(lakes, ("numbers", {"n": 1}), ("echo", {}), ("look", {}))
    assert got.stopped and len(Echo.rows) == 3 and not Look.seen
    runs = {r["operation"]: r["status"] for r in ok(lakes.dispatch("runs.list", limit=20))["runs"]}
    assert runs["pipeline.run"] == "cancelled"
    assert nothing_left(lakes)


def test_an_error_of_its_own_fails_the_step_and_says_no_value(lakes):
    Echo.after = fails(HandlerError(ErrorCategory.INVALID_INPUT, "FAKE", "it broke", "Mend it."))
    Numbers.held = (pa.table({"n": range(25_000)}),)
    res = run(lakes, ("numbers", {"n": 1}), ("echo", {}), ("look", {}))
    error = refused(res, "FAKE")
    assert error.message == "step `s2` (echo): it broke"
    assert res.report["failed"] == "s2" and res.report["steps"][1]["rows"] is None
    Echo.rows.clear()
    Echo.after = fails(RuntimeError(SECRET))
    res = run(lakes, ("numbers", {"n": 1}), ("echo", {}), ("look", {}))
    assert not res.ok and SECRET not in str(res.to_dict())
