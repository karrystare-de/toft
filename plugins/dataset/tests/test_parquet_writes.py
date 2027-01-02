"""dataset.write's rows from a Parquet file its caller made in its own temp scope (`parquet`),
as a pipeline's write step gives them: from main, and as a planned child of a job. The caller
is a made-up module, `maker`, which makes the file and dispatches the write."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tracemalloc
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import toft_dataset
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.params import Params, describe
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Handler, ModuleSpec, Outcome, Planner, Request
from toft.dispatch.calls import own_temp
from toft.session import Session
from toft.testing import ArrowHeld, folder_link, inline_session
from toft_dataset.configs import DatasetConfig
from toft_dataset.types.delta import tables as delta_tables
from toft_dataset.types.duckdb import engine

from .conftest import (
    LINK_KINDS,
    NOT_NULL,
    UNIQUE,
    as_json,
    contract,
    error,
    history,
    lake_folder,
    lake_table_artifacts,
    ok,
    orders,
    own,
    read,
    shown,
    with_ids,
    write,
)

SENTINEL = "ROW-SENTINEL-c0de"
FILE = "rows.parquet"


@dataclass(frozen=True, kw_only=True)
class MakeParams(Params):
    table: str = "sales.orders"
    parquet: str | None = FILE
    mode: str = "append"
    dry_run: bool = False
    level: Classification | None = None
    onto: str | None = None
    onto_id: str | None = None
    both: bool = field(default=False, metadata={"help": "Pass a value too."})


class _Make(Handler):
    module = "maker"
    safety_tier = "S1"
    params_cls = MakeParams
    make: ClassVar[Callable[[ScopedPath], None]]  # fills the caller's temp scope

    def on_handle(self, request: Request) -> Outcome:
        p: MakeParams = request.params
        with own_temp(self.context, request) as temp:
            type(self).make(temp.folder)
            value = orders(1) if p.both else None
            done = self.context.dispatch("dataset.write", value, check=False, **asks(p))
        return Outcome(
            done.status,
            done.report,
            (*done.warnings, *temp.left),
            done.errors,
            metrics=done.metrics,
            classification=done.classification,
        )


def asks(p: MakeParams) -> dict[str, Any]:
    return {
        "table": p.table,
        "mode": p.mode,
        "dry_run": p.dry_run,
        "parquet": p.parquet,
        "classification": p.level,
        "level_from": "step `keep`",
        "onto": p.onto,
        "onto_id": p.onto_id,
    }


class InMain(_Make):
    """Make a file and write it, from main."""

    name = "maker.main"


class InJob(_Make):
    """Make a file and write it, from a job."""

    name = "maker.job"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: MakeParams, planner: Planner) -> None:
        planner.child("dataset.write", **asks(params))


MAKER = ModuleSpec("maker", ModuleConfig, (InMain, InJob))
WHERE = ("maker.main", "maker.job")


@pytest.fixture
def m(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """A session with lake `sales`, `sales.orders` (ids 0 and 1) and `maker`, whose file holds
    ids 5, 6 and 7."""
    holds(monkeypatch, with_ids(5, 6, 7))
    with inline_session(modules=(toft_dataset.MODULE, MAKER)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(session, "sales.orders", orders(2)))
        yield session


def makes(monkeypatch: pytest.MonkeyPatch, make: Callable[[ScopedPath], None]) -> None:
    monkeypatch.setattr(_Make, "make", staticmethod(make), raising=False)


def holds(monkeypatch: pytest.MonkeyPatch, table: pa.Table) -> None:
    makes(monkeypatch, lambda folder: keep(folder / FILE, table))


def keep(file: ScopedPath, table: pa.Table) -> None:
    with file.open("wb") as sink:
        pq.write_table(table, sink, row_group_size=2)


def ids(s: Session, table: str = "sales.orders") -> list[int]:
    return sorted(ok(read(s, table)).value.column("id").to_pylist())


# -- the rows -----------------------------------------------------------------------------


@pytest.mark.parametrize("operation", WHERE)
def test_the_file_s_rows_are_written(m, operation):
    res = ok(m.dispatch(operation))
    assert own(res.report) == {
        "table": "sales.orders",
        "version": 1,
        "rows": 3,
        "mode": "append",
        "created": False,
        "dry_run": False,
        "rows_before": 2,
        "rows_after": 5,
    }
    assert ids(m) == [0, 1, 5, 6, 7] and res.warnings == ()
    new = ok(m.dispatch(operation, table="sales.lines", mode="overwrite"))
    assert (new.report["version"], new.report["created"]) == (0, True)
    assert ids(m, "sales.lines") == [5, 6, 7]


@pytest.mark.parametrize("operation", WHERE)
def test_a_dry_run_counts_them_and_writes_nothing(m, operation):
    res = ok(m.dispatch(operation, dry_run=True))
    assert (res.report["version"], res.report["rows"], res.report["dry_run"]) == (1, 3, True)
    assert shown(m)["version"] == 0
    ok(m.dispatch(operation, table="sales.lines", dry_run=True))
    assert lake_table_artifacts(m) == ["sales.orders"]


WIDE = 80_000  # rows, of 4,000 characters each: 320 MB
A_FEW_PIECES = 160_000_000  # bytes. A piece is 5,000 rows, 20 MB: three wait, one is read
A_FEW_BATCHES = 240_000_000  # and a read holds the batches and row groups on both sides of it


def wide(folder: ScopedPath) -> None:
    schema = pa.schema({"id": pa.int64(), "note": pa.string()})
    with (folder / FILE).open("wb") as sink, pq.ParquetWriter(sink, schema) as out:
        for start in range(0, WIDE, 5000):
            numbers = range(start, start + 5000)
            notes = [f"{i:08d}" * 500 for i in numbers]
            out.write_table(pa.table({"id": list(numbers), "note": notes}, schema=schema))


@pytest.mark.parametrize("rules", [None, UNIQUE])
def test_wide_rows_are_written_and_read_a_piece_at_a_time(m, monkeypatch, rules):
    """A batch is a number of rows, so wide ones make it big; and deltalake gathers batches of
    4,096 rows or fewer until it has some 130,000 rows, which here is the whole file."""
    ok(m.dispatch("maker.main", table="sales.wide", mode="overwrite", dry_run=False))
    if rules is not None:
        ok(contract(m, "sales.wide", rules=rules))
    makes(monkeypatch, wide)
    with ArrowHeld() as written:
        res = ok(m.dispatch("maker.main", table="sales.wide", mode="overwrite"))
    assert res.report["rows"] == WIDE and written.most < A_FEW_PIECES
    groups = [g for f in (lake_folder(m) / "wide").glob("*.parquet") for g in row_groups(f)]
    assert max(groups) <= 5000 and sum(groups) == WIDE + 3  # and the version before it
    with ArrowHeld() as seen, m.dataset.fetch_many(table="sales.wide", size=5000) as cur:
        rows = cur.to_arrow().num_rows
        while not cur.done:
            rows += cur.fetch_many().num_rows
    assert rows == WIDE and seen.most < A_FEW_BATCHES


def test_a_read_does_not_run_ahead_of_who_takes_its_rows(m, monkeypatch):
    """A step that writes what it reads takes its time: left alone, Arrow would by then hold
    up to 1 GiB of the rows to come."""
    makes(monkeypatch, wide)
    ok(m.dispatch("maker.main", table="sales.wide"))
    with ArrowHeld() as held, m.dataset.fetch_many(table="sales.wide", size=1000) as cur:
        assert cur.to_arrow().num_rows == 1000
        settled()
    assert held.most < A_FEW_PIECES


def settled() -> None:
    """Once Arrow has held the same for a while, so nothing is read any more."""
    held, looks = -1, 0
    while looks < 20:
        time.sleep(0.02)
        now = pa.total_allocated_bytes()
        held, looks = now, looks + 1 if now == held else 0


def test_two_writes_at_once_each_hold_a_few_pieces(m, monkeypatch):
    """What one write waits for is its own pieces, not the other's."""
    makes(monkeypatch, wide)
    names = ("sales.wide", "sales.wider")
    ok(m.dispatch("maker.main", table="sales.first", dry_run=True))  # everything it imports
    kept: list[int] = []

    class HandedOn(delta_tables._HandedOn):
        def _wait(self, most: int) -> Iterator[pa.RecordBatch]:
            yield from super()._wait(most)
            kept.append(self._kept)  # 0 as long as it gave up waiting for no piece

    monkeypatch.setattr(delta_tables, "_HandedOn", HandedOn)
    with ArrowHeld() as held, ThreadPoolExecutor(2) as pool:
        writes = [pool.submit(m.dispatch, "maker.main", table=name) for name in names]
        assert [ok(write.result()).report["rows"] for write in writes] == [WIDE, WIDE]
    assert held.most < 2 * A_FEW_PIECES and kept and not any(kept)


@pytest.mark.parametrize("batch_rows", [500, 100_000])
def test_a_reader_s_wide_rows_are_held_a_few_pieces_at_a_time(batch_rows):
    """As `fetch_all(to=)` writes them. In smaller batches than deltalake passes on, too."""
    schema = pa.schema({"id": pa.int64(), "note": pa.string()})

    def batches() -> Iterator[pa.RecordBatch]:
        for start in range(0, WIDE, 1000):
            numbers = range(start, start + 1000)
            yield pa.record_batch([list(numbers), [f"{i:08d}" * 500 for i in numbers]], schema)

    config = DatasetConfig(write_batch_rows=batch_rows)
    with inline_session(modules=(toft_dataset.MODULE,), dataset=config) as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(s, "sales.orders", orders(2)))
        with ArrowHeld() as held:
            rows = pa.RecordBatchReader.from_batches(schema, batches())
            res = ok(write(s, "sales.wide", rows))
        assert res.report["rows"] == WIDE and held.most < A_FEW_PIECES


ON_ONE_THREAD = """
import json
import pyarrow as pa
import toft_dataset
from toft.testing import ArrowHeld, inline_session
from toft_dataset.types.delta import tables

schema = pa.schema({"id": pa.int64(), "note": pa.string()})

def batches():
    for start in range(0, 80_000, 5000):
        numbers = range(start, start + 5000)
        yield pa.record_batch([list(numbers), [f"{i:08d}" * 500 for i in numbers]], schema)

class HandedOn(tables._HandedOn):
    def _wait(self, most):
        yield from super()._wait(most)
        kept.append(self._kept)  # 0 as long as it gave up waiting for no piece

kept, tables._HandedOn = [], HandedOn
with inline_session(modules=(toft_dataset.MODULE,)) as s:
    s.dispatch("storage.create", scope="work/sales", kind="lake").raise_for_error()
    rows = pa.RecordBatchReader.from_batches(schema, batches())
    with ArrowHeld() as held:
        done = s.dispatch("dataset.write", rows, table="sales.wide").raise_for_error()
    print(json.dumps([done.report["rows"], held.most, kept]))
"""


def test_a_write_that_waits_for_its_pieces_leaves_deltalake_the_thread(tmp_path):
    """deltalake reads the rows on the threads it writes them with, one a core. A write that
    kept its thread as it waited stopped them all once as many waited: one, on one core."""
    done = subprocess.run(
        [sys.executable, "-c", ON_ONE_THREAD],
        env={**os.environ, "TOKIO_WORKER_THREADS": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        cwd=tmp_path,
    )
    assert done.returncode == 0, done.stderr
    rows, most, kept = json.loads(done.stdout)
    assert rows == WIDE and most < A_FEW_PIECES
    assert kept and not any(kept)  # it waited, and gave up waiting for no piece


def test_row_groups_are_sized_by_many_rows_not_by_the_first(m):
    """A file takes 32,767 row groups. One wide row first, a dictionary beside each batch, or
    small batches say little of the rest."""
    one = pa.table({"id": [-1], "note": ["x" * 600_000]})
    rest = pa.table({"id": range(1_000_000), "note": [f"n{i % 100}" for i in range(1_000_000)]})
    ok(write(m, "sales.first_wide", pa.concat_tables([one, rest])))
    words = pa.array([f"{i:036d}" for i in range(200_000)]).dictionary_encode()
    chunks = pa.table({"id": range(200_000), "word": words}).to_batches(max_chunksize=10_000)
    ok(write(m, "sales.words", pa.Table.from_batches(chunks)))
    for name, rows, most in (("first_wide", 1_000_001, 2), ("words", 200_000, 1)):
        (file,) = (lake_folder(m) / name).glob("*.parquet")
        assert sum(row_groups(file)) == rows and len(row_groups(file)) <= most, name


def test_what_was_read_of_the_file_is_let_go(m, monkeypatch):
    """pyarrow keeps the bytes of each row group it has read until the file is closed, unless
    told not to; they are Python's, which Arrow does not count."""
    notes = [os.urandom(1000).hex() for _ in range(20_000)]  # 40 MB that no codec makes less
    rows = pa.table({"id": list(range(20_000)), "note": notes})

    def fill(folder: ScopedPath) -> None:
        with (folder / FILE).open("wb") as sink:
            pq.write_table(rows, sink, row_group_size=1000)

    makes(monkeypatch, fill)
    ok(m.dispatch("maker.main", table="sales.wide"))  # everything it imports
    tracemalloc.start()
    try:
        ok(m.dispatch("maker.main", table="sales.wide"))
        _, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert most < 20_000_000


def row_groups(file: Any) -> list[int]:
    held = pq.read_metadata(file)
    return [held.row_group(i).num_rows for i in range(held.num_row_groups)]


def test_the_file_is_never_read_whole(m, monkeypatch):
    def whole(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("the whole file was read into memory")

    with monkeypatch.context() as patched:
        for owner, name in (
            (pq, "read_table"),
            (pq.ParquetFile, "read"),
            (pq.ParquetDataset, "read"),
        ):
            patched.setattr(owner, name, whole)
        ok(m.dispatch("maker.main"))
        ok(contract(m, rules=UNIQUE))
        holds(patched, with_ids(9))
        ok(m.dispatch("maker.main"))
    assert ids(m) == [0, 1, 5, 6, 7, 9]


# -- the contract -------------------------------------------------------------------------


@pytest.mark.parametrize("operation", WHERE)
def test_the_table_s_contract_is_tested_over_the_file(m, monkeypatch, operation):
    ok(contract(m, rules=UNIQUE))
    res = ok(m.dispatch(operation))
    assert res.report["verdicts"][0]["passed"] is True and res.report["version"] == 1
    holds(monkeypatch, with_ids(1, 8))  # 1 is in the table
    bad = m.dispatch(operation)
    assert error(bad).code == "CONTRACT_FAILED"
    assert bad.report["verdicts"][0]["violations"] == 1 and bad.report["version"] == 1
    dry = m.dispatch(operation, dry_run=True)
    assert error(dry).code == "CONTRACT_FAILED" and dry.report["dry_run"] is True
    assert ids(m) == [0, 1, 5, 6, 7]


def test_a_file_changed_after_its_contract_was_tested_writes_the_rows_that_were(m, monkeypatch):
    """What is tested is what is written: both read a copy the write made for itself."""
    kept: list[ScopedPath] = []

    def make(folder: ScopedPath) -> None:
        kept.append(folder / FILE)
        keep(kept[0], with_ids(5, 6))

    makes(monkeypatch, make)
    ok(contract(m, rules=UNIQUE))
    tested = engine.contract

    def changed(*args: Any, **kwargs: Any) -> Any:
        verdicts = tested(*args, **kwargs)
        try:
            keep(kept[0], with_ids(0, 0))  # breaks the contract
        except PermissionError:  # Windows: the write holds the file open
            assert os.name == "nt"
        return verdicts

    monkeypatch.setattr(engine, "contract", changed)
    ok(m.dispatch("maker.main"))
    assert ids(m) == [0, 1, 5, 6]


# -- the level ----------------------------------------------------------------------------


@pytest.mark.parametrize("operation", WHERE)
def test_rows_above_the_lake_are_refused_before_the_file_is_looked_at(m, monkeypatch, operation):
    makes(monkeypatch, lambda folder: None)  # there is no file
    e = error(m.dispatch(operation, level="confidential"))
    assert e.code == "CLASSIFICATION_BLOCKED" and "step `keep`" in e.hint


# -- a file that is not the caller's, or no Parquet file -------------------------------------


@pytest.mark.parametrize("operation", WHERE)
@pytest.mark.parametrize(
    ("parquet", "code"),
    [
        ("../rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("a/../../rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("/rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("C:/Users/rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("C:rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("//host/share/rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("work/sales:rows.parquet", "INVALID_NAME"),
        ("", "INVALID_NAME"),
        ("gone.parquet", "VALUE_NOT_FOUND"),
        ("folder", "VALUE_UNREADABLE"),
        ("text.parquet", "VALUE_UNREADABLE"),
        ("empty.parquet", "VALUE_UNREADABLE"),
    ],
)
def test_any_other_file_is_refused(m, monkeypatch, operation, parquet, code):
    def make(folder: ScopedPath) -> None:
        (folder / "folder").mkdir()
        (folder / "text.parquet").write_text(f"id\n{SENTINEL}\n")
        (folder / "empty.parquet").write_bytes(b"")

    makes(monkeypatch, make)
    res = m.dispatch(operation, parquet=parquet)
    e = error(res)
    assert e.code == code and SENTINEL not in as_json(res) + history(m)
    assert shown(m)["version"] == 0


@pytest.mark.parametrize("operation", WHERE)
def test_another_run_s_temp_scope_is_refused(m, monkeypatch, operation):
    """By a way out of the caller's own, or by its whole path."""
    other: dict[str, str] = {}

    def make(folder: ScopedPath) -> None:
        if not other:
            keep(folder / FILE, with_ids(5))
            other["name"], other["path"] = folder.scope, str(folder.os_path_to_read())
            for given in inner():
                e = error(m.dispatch(operation, parquet=given))
                assert e.code in ("PATH_OUTSIDE_SCOPE", "INVALID_NAME"), given

    def inner() -> tuple[str, ...]:
        name, path = other["name"], other["path"]
        return f"../{name}/{FILE}", f"{path}/{FILE}", f"{name}:{FILE}"

    makes(monkeypatch, make)
    ok(m.dispatch(operation, table="sales.lines"))
    assert shown(m)["version"] == 0


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_out_of_the_temp_scope_is_refused(m, monkeypatch, tmp_path, kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    pq.write_table(with_ids(5), outside / FILE)

    def make(folder: ScopedPath) -> None:
        folder_link(folder.os_path_to_write() / "way", outside, kind)
        if kind == "symlink":
            (folder.os_path_to_write() / FILE).symlink_to(outside / FILE)

    makes(monkeypatch, make)
    assert error(m.dispatch("maker.main", parquet=f"way/{FILE}")).code == "PATH_OUTSIDE_SCOPE"
    if kind == "symlink":
        assert error(m.dispatch("maker.main")).code == "PATH_OUTSIDE_SCOPE"
    assert shown(m)["version"] == 0 and (outside / FILE).exists()


def test_a_hard_linked_file_is_refused(m, monkeypatch, tmp_path):
    pq.write_table(with_ids(5), tmp_path / FILE)
    makes(monkeypatch, lambda f: os.link(tmp_path / FILE, f.os_path_to_write() / FILE))
    assert error(m.dispatch("maker.main")).code == "HARD_LINKED_FILE"


@pytest.mark.parametrize("names", [("id", "id"), ("id", "ID")])
def test_two_columns_of_one_name_are_refused(m, monkeypatch, names):
    holds(monkeypatch, pa.table([pa.array([1]), pa.array([2])], names=list(names)))
    assert error(m.dispatch("maker.main", table="sales.lines")).code == "DUPLICATE_COLUMNS"


def test_a_damaged_file_writes_nothing_and_keeps_no_value(m, monkeypatch):
    """Its footer is whole and its pages are not: it fails as its rows are read."""

    def make(folder: ScopedPath) -> None:
        keep(folder / FILE, with_ids(5, 6, 7, note=SENTINEL))
        data = bytearray((folder / FILE).read_bytes())
        data[4:600] = b"\xff" * 596
        (folder / FILE).write_bytes(bytes(data))

    makes(monkeypatch, make)
    res = m.dispatch("maker.main")
    assert error(res).code == "VALUE_STREAM_FAILED"
    assert SENTINEL not in as_json(res) + history(m)
    assert ids(m) == [0, 1]
    left = [p.name for p in lake_folder(m).glob("orders/*.parquet")]
    assert len(left) == 1  # the table's own file


def test_a_file_and_a_value_are_not_both_taken(m):
    e = error(m.dispatch("maker.main", both=True))
    assert e.code == "INVALID_PARAMS" and "parquet" in e.message
    assert error(m.dispatch("maker.main", parquet=None)).code == "VALUE_NOT_ARROW"


def test_a_user_can_pass_neither_the_file_nor_the_level(m):
    for given in ({"parquet": FILE}, {"classification": "public"}, {"level_from": "me"}):
        for value in (None, orders(1)):
            assert error(write(m, "sales.orders", value, **given)).code == "INVALID_PARAMS"
    (cls,) = [h for h in toft_dataset.MODULE.handlers if h.name == "dataset.write"]
    offered = {f.name for f in describe(cls.params_cls)}
    assert offered.isdisjoint({"parquet", "classification", "level_from"})
    assert shown(m)["version"] == 0


def test_the_file_is_let_go_before_the_caller_removes_it(m, monkeypatch):
    """A failed write too: Windows removes no file that is open."""
    seen: list[ScopedPath] = []

    def make(folder: ScopedPath) -> None:
        seen.append(folder)
        keep(folder / FILE, with_ids(5))

    makes(monkeypatch, make)
    real = delta_tables.write

    def refused(*args: Any, **kwargs: Any) -> Any:
        real(*args, **kwargs)
        raise OSError("after the rows were read")

    monkeypatch.setattr(delta_tables, "write", refused)
    res = m.dispatch("maker.main")
    assert error(res).code == "UNEXPECTED_ERROR" and res.warnings == ()
    assert not seen[0].exists()


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("make", WHERE)
def test_rows_made_for_something_else_are_refused_by_the_dry_run_too(m, make, dry_run, ruled):
    """What the caller says that they are made for: a version, no table, or any one there is."""
    if ruled:
        ok(contract(m, rules=[NOT_NULL]))
    at, new = shown(m)["version_id"], "sales.fresh"

    def made(table: str, onto: str, onto_id: str | None = None) -> Any:
        how = {"mode": "overwrite", "dry_run": dry_run, "onto": onto, "onto_id": onto_id}
        return m.dispatch(make, table=table, **how)

    assert error(made("sales.orders", "no_table")).code == "TABLE_CHANGED"
    assert error(made("sales.orders", "version", "0" * 16)).code == "TABLE_CHANGED"
    assert error(made(new, "version", at)).code == "TABLE_GONE"
    assert error(made(new, "any_version")).code == "TABLE_GONE"
    assert shown(m)["version"] == 0
    for table, *onto in (("sales.orders", "version", at), ("sales.orders", "any_version"),
                         (new, "no_table")):  # fmt: skip
        assert ok(made(table, *onto)).report["rows"] == 3
