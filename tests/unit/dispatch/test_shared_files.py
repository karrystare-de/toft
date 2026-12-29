"""A file a child call shares with its caller, in the caller's own temp scope: `fetch_all`
keeps a source's rows in one (`to_parquet`), and `toft.dispatch.values.shared_file` finds it.
The caller here is a made-up operation in main with a temp scope of its own (`own_temp`), or
one in a job, whose calls share the job's."""

from __future__ import annotations

import errno
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft import modules
from toft.contracts import Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, describe
from toft.dispatch import (
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Planner,
    Request,
)
from toft.dispatch.calls import own_temp
from toft.session import Session
from toft.testing import inline_session


@pytest.fixture(autouse=True)
def only_managing_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)


@dataclass(frozen=True, kw_only=True)
class CountParams(Params):
    n: int = field(metadata={"help": "How many rows."})
    batch: int = field(default=4, metadata={"help": "Rows a batch, whatever was asked for."})
    fault: str | None = field(default=None, metadata={"help": "Break after the first batch."})
    columns: bool = field(default=True, metadata={"help": "False: records with no columns."})


class Count(FetchHandler):
    """The numbers from 0, in batches the caller can't choose."""

    module = "count"
    source_cls = CountParams
    runs_in = "main"
    child_in_runtime = True
    given: ClassVar[list[int]] = []  # the rows of each batch the source gave
    asked: ClassVar[list[int | None]] = []  # what each call said it reads first
    closed: ClassVar[list[bool]] = []

    def batches(self, params: CountParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self.asked.append(self.first_rows(params))
        try:
            if not params.columns:
                yield pa.RecordBatch.from_pylist([])
                return
            for start in range(0, max(params.n, 1), params.batch):
                ids = pa.array(range(start, min(start + params.batch, params.n)), pa.int64())
                self.given.append(len(ids))
                yield pa.record_batch({"id": ids})
                if params.fault == "error":
                    raise HandlerError(ErrorCategory.EXTERNAL, "SOURCE_BROKE", "it broke", "Retry.")
                if params.fault == "full":
                    raise OSError(errno.ENOSPC, "MARKER-VALUE")
        finally:
            self.closed.append(True)

    def source_report(self) -> Mapping[str, Any]:
        return {"from": "count"}

    def source_classification(self, params: Params) -> Classification | None:
        return Classification.CONFIDENTIAL


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    file: str = "rows.parquet"
    n: int = 10
    batch: int = 4
    max_rows: int | None = None
    fault: str | None = None
    columns: bool = True
    scoped: bool = True
    to: str | None = None


class _Keep(Handler):
    module = "keep"
    safety_tier = "S0"
    params_cls = KeepParams

    def on_handle(self, request: Request) -> Outcome:
        if not request.params.scoped:
            return self.fetched(request, None)
        with own_temp(self.context, request) as temp:
            return self.fetched(request, temp.folder)

    def fetched(self, request: Request, folder: Any) -> Outcome:
        p: KeepParams = request.params
        res = self.context.dispatch("count.fetch_all", check=False, **asks(p))
        report = {**res.report, "level": res.classification, "value": res.value is not None}
        if folder is not None:
            report["files"] = [f.name for f in folder.iterdir()]
        if res.ok:
            file = pq.ParquetFile(folder.joinpath(*p.file.split("/")).os_path_to_read())
            with file:
                report["ids"] = file.read().column("id").to_pylist()
                report["groups"] = file.num_row_groups
        return Outcome(res.status, report, res.warnings, res.errors, metrics=res.metrics)


def asks(p: KeepParams) -> dict[str, Any]:
    names = ("n", "batch", "max_rows", "fault", "columns", "to")
    return {**{name: getattr(p, name) for name in names}, "to_parquet": p.file}


class InMain(_Keep):
    """Keep a source's rows, from main."""

    name = "keep.main"


class InJob(_Keep):
    """Keep a source's rows, from a job."""

    name = "keep.job"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: KeepParams, planner: Planner) -> None:
        planner.child("count.fetch_all", **asks(params))


KEEP = ModuleSpec("keep", ModuleConfig, (InMain, InJob))
COUNT = ModuleSpec("count", FetchConfig, Count.verbs())
WHERE = ("keep.main", "keep.job")


@pytest.fixture
def s() -> Iterator[Session]:
    for seen in (Count.given, Count.asked, Count.closed):
        seen.clear()
    with inline_session(modules=(KEEP, COUNT), count=FetchConfig(fetch_size=8)) as session:
        yield session


def no_temp_left(s: Session) -> bool:
    return s.dispatch("storage.list", kind="temp").report["scopes"] == []


@pytest.mark.parametrize("operation", WHERE)
def test_a_child_fetch_keeps_every_row_in_its_callers_temp_scope(s, operation):
    res = s.dispatch(operation, n=20)
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["ids"] == list(range(20)) and res.report["files"] == ["rows.parquet"]
    assert res.report["groups"] == 3  # of the module's fetch_size, not of the source's batches
    assert res.metrics["rows"] == 20 and res.report["from"] == "count"
    assert res.report["level"] == "confidential"
    assert res.report["value"] is False  # the rows are in the file only
    assert Count.asked == [None] and Count.closed == [True]
    assert no_temp_left(s)


def test_the_modules_max_rows_does_not_cut_a_file():
    config = FetchConfig(max_rows=5)
    with inline_session(modules=(KEEP, COUNT), count=config) as s:
        res = s.dispatch("keep.main", n=9)
    assert res.status is Status.SUCCESS and res.report["ids"] == list(range(9))


@pytest.mark.parametrize(("n", "cap", "kept"), [(1000, 6, 6), (5, 6, 5), (6, 6, 6)])
def test_max_rows_stops_the_source_at_that_row(s, n, cap, kept):
    """It asks for no row after it, and a source that gives more is cut and closed."""
    res = s.dispatch("keep.main", n=n, batch=4, max_rows=cap)
    assert res.status is Status.SUCCESS and res.warnings == ()
    assert res.report["ids"] == list(range(kept))
    assert Count.asked == [cap] and Count.closed == [True]
    assert sum(Count.given) <= cap + 2  # the batch the cap falls in, and none after it


def test_no_row_keeps_the_columns(s):
    res = s.dispatch("keep.main", n=0)
    assert res.ok and res.report["ids"] == [] and res.metrics["rows"] == 0


def test_records_with_no_columns_are_no_records(s):
    res = s.dispatch("keep.main", columns=False)
    assert res.status is Status.FAILED
    (error,) = res.errors
    assert error.code == "NO_RECORDS" and error.hint
    assert res.report["files"] == []


def test_a_source_that_fails_leaves_no_file(s):
    res = s.dispatch("keep.main", n=9, fault="error")
    assert [e.code for e in res.errors] == ["SOURCE_BROKE"]
    assert res.report["files"] == [] and Count.closed == [True]


def test_a_sources_own_full_disk_is_not_said_of_the_file(s):
    """As a file that can't be written is told, VALUE_NOT_WRITTEN: the call met it, not the file."""
    (error,) = s.dispatch("keep.main", n=9, fault="full").errors
    assert (
        error.code == "DISK_FULL" and error.message == "count.fetch_all stopped: the disk is full"
    )
    assert "MARKER-VALUE" not in f"{error.message} {error.hint}"


@pytest.mark.parametrize("operation", WHERE)
@pytest.mark.parametrize(
    ("file", "code"),
    [
        ("../rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("a/../../rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("/rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("C:/rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("C:rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("//host/share/rows.parquet", "PATH_OUTSIDE_SCOPE"),
        ("other:rows.parquet", "INVALID_NAME"),
        ("", "INVALID_NAME"),
        (".", "INVALID_NAME"),
        ("nul", "INVALID_NAME"),
    ],
)
def test_a_file_anywhere_else_is_refused_before_the_source_is_read(s, operation, file, code):
    res = s.dispatch(operation, file=file)
    assert [e.code for e in res.errors] == [code]
    assert Count.given == [] and no_temp_left(s)


def test_a_caller_with_no_temp_scope_shares_no_file(s):
    res = s.dispatch("keep.main", scoped=False)
    assert [e.code for e in res.errors] == ["NO_CALLER_TEMP"] and Count.given == []


def test_a_file_is_never_written_over(s, monkeypatch):
    real = _Keep.fetched

    def twice(self: _Keep, request: Request, folder: Any) -> Outcome:
        real(self, request, folder)
        return real(self, request, folder)

    monkeypatch.setattr(_Keep, "fetched", twice)
    res = s.dispatch("keep.main")
    assert [e.code for e in res.errors] == ["VALUE_NOT_WRITTEN"]


def test_a_file_that_cannot_be_written_is_value_not_written(s, monkeypatch):
    """A full disk, as pyarrow's writer meets it."""

    def full(self: Any, *args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "MARKER-VALUE")

    monkeypatch.setattr(pq.ParquetWriter, "write_table", full)
    res = s.dispatch("keep.main")
    (error,) = res.errors
    assert error.code == "VALUE_NOT_WRITTEN" and "MARKER-VALUE" not in str(res.to_dict())
    assert res.report["files"] == [] and Count.closed == [True] and no_temp_left(s)


def test_a_user_cannot_pass_it(s, tmp_path: Path):
    res = s.dispatch("count.fetch_all", n=1, to_parquet=str(tmp_path / "rows.parquet"))
    assert [e.code for e in res.errors] == ["INVALID_PARAMS"]
    assert not (tmp_path / "rows.parquet").exists()
    (fetch_all,) = [h for h in COUNT.handlers if h.name == "count.fetch_all"]
    assert "to_parquet" not in {f.name for f in describe(fetch_all.params_cls)}


def test_rows_go_to_a_file_or_to_a_lake_table_not_both(s):
    res = s.dispatch("keep.main", to="sales.orders")
    assert [e.code for e in res.errors] == ["INVALID_PARAMS"] and Count.given == []
