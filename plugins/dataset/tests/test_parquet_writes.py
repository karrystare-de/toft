"""dataset.write's rows from a Parquet file its caller made in its own temp scope (`parquet`),
as a pipeline's write step gives them: from main, and as a planned child of a job. The caller
is a made-up module, `maker`, which makes the file and dispatches the write."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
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
from toft.testing import folder_link, inline_session
from toft_dataset.types.delta import tables as delta_tables
from toft_dataset.types.duckdb import engine

from .conftest import (
    LINK_KINDS,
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
