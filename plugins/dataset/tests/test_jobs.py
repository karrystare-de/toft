"""dataset.write and the fetch verbs inside a job: a runtime source's `fetch_all(to=...)`
plans the write as a child (its path, its level and, for a new table, a deferred register)
and runs it in the same runtime; and `fetch_all(to=)` from main, where the dataset source and
its write both run in main."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pytest

import toft_dataset
from toft.artifacts import owners
from toft.contracts import ExecutionResult, Status
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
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
from toft.dispatch.writes import read_writes
from toft.testing import RemoteBox, folder_link, inline_session, plan_of, remove_folder_link
from toft_dataset import handlers
from toft_dataset.configs import DatasetConfig

from .conftest import (
    UNIQUE,
    as_json,
    contract,
    dataset_catalog,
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

SENTINEL = "ROW-SENTINEL-5e1a"


@dataclass(frozen=True, kw_only=True)
class SourceParams(Params):
    level: Classification | None = field(
        default=None, metadata={"help": "The level the source says its rows are."}
    )
    planned: Classification | None = field(
        default=None, metadata={"help": "The level its plan says they will be."}
    )
    empty: bool = field(default=False, metadata={"help": "No records: a batch of no columns."})
    fail: str | None = field(default=None, metadata={"help": "Break after a batch: how."})
    nanos: bool = field(default=False, metadata={"help": "Timestamps in nanoseconds."})


class Source(FetchHandler):
    """Two batches of three orders, made up in the runtime (a fixture for fetch_all(to=))."""

    module = "feeder"
    source_cls = SourceParams

    def batches(self, params: SourceParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        if params.empty:
            yield pa.RecordBatch.from_pylist([])  # a JSON `[]`: no records, no columns
            return
        if params.nanos:  # Delta keeps microseconds: the write cuts these
            yield pa.record_batch({"ts": pa.array([1_000_000_001, 2], pa.timestamp("ns", "UTC"))})
            return
        schema = orders(0).schema
        for start in (0, 3):
            rows = [r | {"id": start + r["id"]} for r in orders(3).to_pylist()]
            yield pa.RecordBatch.from_pylist(rows, schema=schema)
            if params.fail == "error":
                raise HandlerError(ErrorCategory.EXTERNAL, "SOURCE_BROKE", "it broke", "Retry.")
            if params.fail == "bug":
                raise ValueError(f"the source broke at {SENTINEL}")

    def source_classification(self, params: SourceParams) -> Classification | None:
        return params.level

    @classmethod
    def planned_classification(cls, params: SourceParams, ask: Any) -> Classification | None:
        return params.planned

    def source_label(self, params: SourceParams) -> str:
        return "the made-up export"


@dataclass(frozen=True, kw_only=True)
class FeedParams(Params):
    table: str = field(metadata={"help": "The lake table to write."})
    dry_run: bool = field(default=False, metadata={"help": "Write nothing; say what would be."})
    probe: bool = field(
        default=False, metadata={"help": "A call that writes, whose child write is a dry run."}
    )
    careless: bool = field(default=False, metadata={"help": "It passes no dry_run on."})


BEFORE_WRITE: list[Callable[[], None]] = []
MID_WRITE: list[Callable[[], None]] = []  # and between the first batch and the second
AFTER_WRITE: list[Callable[[Request], None]] = []


class Feed(Handler):
    """Write two batches of three rows to a lake table as a reader, from the runtime."""

    name = "feeder.feed"
    module = "feeder"
    params_cls = FeedParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: FeedParams, planner: Planner) -> None:
        dry_run = params.probe or (params.dry_run and not params.careless)
        planner.child("dataset.write", table=params.table, dry_run=dry_run)

    def on_handle(self, request: Request) -> Outcome:
        for step in BEFORE_WRITE:  # a test's change between the plan and the write
            step()
        schema = orders(0).schema

        def batches() -> Iterator[pa.RecordBatch]:
            for start in (0, 3):
                for step in MID_WRITE if start else ():
                    step()
                rows = [r | {"id": start + r["id"]} for r in orders(3).to_pylist()]
                yield pa.RecordBatch.from_pylist(rows, schema=schema)

        reader = pa.RecordBatchReader.from_batches(schema, batches())
        p = request.params
        res = self.context.dispatch(
            "dataset.write", value=reader, table=p.table, dry_run=p.dry_run or p.probe
        )
        for look in AFTER_WRITE:
            look(request)
        return Outcome(report=dict(res.report), metrics=dict(res.metrics))


FEEDER = ModuleSpec("feeder", FetchConfig, (Feed, *Source.verbs()))


@dataclass(frozen=True, kw_only=True)
class PagedParams(Params):
    start: int = field(default=0, metadata={"help": "The first page's first id."})


class Paged(FetchHandler):
    """Two pages of two orders, then an empty one: a source that knows it may have more, as
    an API that names its next page."""

    module = "paged"
    source_cls = PagedParams

    def batches(self, params: PagedParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        schema = orders(0).schema
        for page, count in enumerate((2, 2, 0)):
            self._more = count > 0
            ids = range(params.start + 2 * page, params.start + 2 * page + count)
            rows = with_ids(*ids).to_pylist()
            yield pa.RecordBatch.from_pylist(rows, schema=schema)

    def may_have_more(self) -> bool:
        return self._more


PAGED = ModuleSpec("paged", FetchConfig, Paged.verbs())


@pytest.fixture
def j():
    small = DatasetConfig(write_batch_rows=2)
    with inline_session(modules=(toft_dataset.MODULE, FEEDER), dataset=small) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield session


@pytest.fixture
def in_runtime(monkeypatch) -> list[bool]:
    """Whether each dataset.write ran in the runtime (its request planned, from the ticket)."""
    seen: list[bool] = []
    real = handlers.Write.on_handle

    def on_handle(self, request):
        seen.append(request.planned is not None)
        return real(self, request)

    monkeypatch.setattr(handlers.Write, "on_handle", on_handle)
    return seen


def plan(j, operation: str, *, dry_run: bool = False, **params: Any):
    """The plan main makes of `operation` (a runtime call) with `params`."""
    return plan_of(j, operation, dry_run=dry_run, **params)


def test_fetch_all_to_plans_the_write_as_a_child_with_its_path_and_register(j):
    got = plan(j, "feeder.fetch_all", to="sales.orders", planned="internal")
    (child,) = got.children
    assert (child.module, child.operation) == ("feeder", "dataset.write")
    assert dict(child.params) == {
        "table": "sales.orders",
        "mode": "append",
        "keys": (),
        "dry_run": False,
        "allow_classification": None,
        "classification": "internal",
        "level_from": None,
        "onto": None,
        "onto_id": None,
        "parquet": None,
    }
    assert "dataset" in got.features  # the runtime installs the plugin to run it
    (path,) = [a.call for a in got.answers if a.call.operation == "storage.path"]
    assert (path.module, dict(path.params)) == (
        "dataset",
        {"scope": "work/sales", "relative": "orders", "write": True},
    )
    (register,) = got.deferred  # a new table: registered once the job is done
    assert register.call.operation == "artifacts.ensure" and register.call.module == "dataset"
    assert (register.call.params["type"], register.call.params["name"]) == (
        "lake_table",
        "sales.orders",
    )
    ok(write(j, "sales.orders", orders()))  # now it has its artifact: nothing to register
    assert plan(j, "feeder.fetch_all", to="sales.orders").deferred == ()


def test_a_runtime_source_writes_a_lake_table_in_its_own_runtime(j, in_runtime):
    res = ok(j.dispatch("feeder.fetch_all", to="sales.orders"))
    assert in_runtime == [True]  # the write ran in the job's runtime, not in main
    assert res.value is None  # `written`, not rows
    assert own(res.report["written"]) == {
        "table": "sales.orders",
        "version": 0,
        "rows": 6,
        "mode": "append",
        "created": True,
        "dry_run": False,
    }
    assert (res.metrics["rows"], res.metrics["batches"]) == (6, 4)  # 2 + 1, 2 + 1
    (effect,) = res.report["effects"]  # main applied the deferred register after the job
    assert (effect["type"], effect["name"]) == ("lake_table", "sales.orders")
    assert lake_table_artifacts(j) == ["sales.orders"]
    back = ok(read(j, "sales.orders")).value
    assert sorted(back.column("id").to_pylist()) == list(range(6))
    again = ok(j.dispatch("feeder.fetch_all", to="sales.orders", mode="overwrite"))
    assert (again.report["written"]["version"], again.report["written"]["created"]) == (1, False)
    assert "effects" not in again.report


def merged(j, **params: Any) -> Any:
    """The six made-up orders, ids 0 to 5 (note `x`), merged into sales.orders by a job."""
    return j.dispatch("feeder.fetch_all", to="sales.orders", mode="merge", **params)


def test_a_job_merges_in_its_own_runtime(j, in_runtime):
    ok(write(j, "sales.orders", with_ids(4, 9, note="old")))
    for version in (1, 2):  # the same rows again change nothing
        report = own(ok(merged(j, keys=["id"])).report["written"])
        assert (report["mode"], report["version"], report["rows"]) == ("merge", version, 6)
        rows = ok(read(j, "sales.orders")).value.to_pylist()
        assert sorted((r["id"], r["note"]) for r in rows) == [
            *((i, "x") for i in range(6)),
            (9, "old"),
        ]
    assert in_runtime == [False, True, True]


def test_a_job_s_merge_keeps_the_contract_and_its_keys(j, in_runtime):
    e = error(merged(j))
    assert e.code == "INVALID_PARAMS" and "`keys`" in e.hint
    assert in_runtime == []  # refused while planning
    ok(write(j, "sales.orders", with_ids(4, 9, note="old")))
    ok(contract(j, rules=[{"type": "row_count", "max": 7}]))
    ok(merged(j, keys=["id"]))  # seven rows; an append would make it eight
    ok(contract(j, rules=[{"type": "row_count", "max": 6}]))
    assert error(merged(j, keys=["id"])).code == "CONTRACT_FAILED"
    assert error(merged(j, keys=["note"])).code == "MERGE_DUPLICATE_KEYS"
    assert error(merged(j, keys=["nope"])).code == "INVALID_PARAMS"
    assert shown(j)["version"] == 1


def test_a_job_s_write_is_refused_when_the_lake_became_a_link_after_the_plan(
    j, tmp_path, monkeypatch
):
    """The lake's folder swapped for a link to a folder outside TOFT_HOME between the plan
    and the job's write: refused as main refuses it (PATH_OUTSIDE_SCOPE), nothing written
    outside."""
    ok(write(j, "sales.orders", orders()))
    lake = lake_folder(j, "work/sales")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    moved = lake.with_name("sales-moved")

    def swap() -> None:
        lake.rename(moved)
        folder_link(lake, outside)

    monkeypatch.setattr(sys.modules[__name__], "BEFORE_WRITE", [swap])
    try:
        res = j.dispatch("feeder.feed", table="sales.orders")
    finally:
        remove_folder_link(lake)
        moved.rename(lake)
    assert error(res).code == "PATH_OUTSIDE_SCOPE"
    assert list(outside.iterdir()) == []
    assert ok(j.dispatch("dataset.show", table="sales.orders")).report["version"] == 0


def test_from_python_a_fetch_all_to_returns_the_report(j):
    got = j.feeder.fetch_all(to="sales.orders")
    assert got["written"]["rows"] == 6


def test_a_cut_timestamp_s_warning_reaches_the_fetch_all_to_result(j):
    """The design: TIMESTAMP_TRUNCATED comes on a first write and an append, and through
    fetch_all(to=)."""
    for _ in ("first", "append"):
        res = ok(j.dispatch("feeder.fetch_all", nanos=True, to="sales.ns"))
        assert [w.code for w in res.warnings] == ["TIMESTAMP_TRUNCATED"]


def test_max_rows_with_to_is_refused(j):
    e = error(j.dispatch("feeder.fetch_all", to="sales.orders", max_rows=5))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "max_rows" in e.message
    e = error(j.dispatch("dataset.fetch_all", table="sales.orders", to="sales.copy", max_rows=5))
    assert e.code == "INVALID_PARAMS"  # main's own verbs check it too, with no plan


@pytest.mark.parametrize("mode", ["append", "overwrite"])
def test_a_source_with_no_records_writes_nothing(j, mode):
    ok(write(j, "sales.orders", orders()))
    res = ok(j.dispatch("feeder.fetch_all", to="sales.orders", empty=True, mode=mode))
    (w,) = res.warnings
    said = "the made-up export holds no records: nothing was written to sales.orders"
    if mode == "overwrite":
        said += "; an overwrite with no records leaves any earlier rows in place"
    assert (w.code, w.message) == ("NO_RECORDS", said)
    assert w.hint == (  # a source with no fix of its own: the general one
        "Nothing to do if the source was empty this time; otherwise check that the call "
        "reads what you meant (its params), and run it again."
    )
    written = res.report["written"]
    assert (written["rows"], written["version"], written["created"]) == (0, None, False)
    shown = ok(j.dispatch("dataset.show", table="sales.orders")).report
    assert (shown["version"], shown["rows"]) == (0, 2)
    ok(j.dispatch("feeder.fetch_all", to="sales.new", empty=True))
    assert "sales.new" not in lake_table_artifacts(j)
    assert not (lake_folder(j) / "new").exists()


def test_a_level_the_plan_never_saw_is_refused_before_the_write(j, in_runtime):
    for planned in (None, "public"):
        res = j.dispatch("feeder.fetch_all", to="sales.orders", level="internal", planned=planned)
        e = error(res)
        assert (e.code, e.category) == ("CLASSIFICATION_NOT_PLANNED", ErrorCategory.PERMISSION)
        assert "internal" in e.message
        assert res.classification == "internal"  # the call keeps the source's level
    assert in_runtime == []  # no write was dispatched
    assert lake_table_artifacts(j) == [] and not (lake_folder(j) / "orders").exists()
    # a planned level stricter than the source's: the rows are written at the planned one
    ok(j.dispatch("storage.mark", scope="work/sales", classification="confidential"))
    res = ok(
        j.dispatch("feeder.fetch_all", to="sales.orders", level="internal", planned="confidential")
    )
    assert res.classification == "confidential" and res.report["written"]["rows"] == 6


def test_rows_stricter_than_the_lake_are_refused_while_planning(j, in_runtime, monkeypatch):
    """The plan has the lake's level and the rows': a write into a lake that holds less is
    refused before a runtime starts or a row is read."""
    planned = "confidential"
    e = error(j.dispatch("feeder.fetch_all", to="sales.orders", planned=planned, level=planned))
    assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
    assert e.hint.startswith("The rows are confidential because of the operation that ")
    assert "--allow-classification confidential" in e.hint
    assert in_runtime == [] and lake_table_artifacts(j) == []
    res = ok(
        j.dispatch(
            "feeder.fetch_all",
            to="sales.orders",
            planned=planned,
            level=planned,
            allow_classification=planned,
        )
    )
    assert res.report["written"]["classification_override"] == {
        "value": "confidential",
        "scope": "internal",
        "allowed": "confidential",
    }


def test_a_source_that_fails_midway_fails_the_call_with_its_own_error(j):
    e = error(j.dispatch("feeder.fetch_all", to="sales.orders", fail="error"))
    assert e.code == "SOURCE_BROKE"
    broken = j.dispatch("feeder.fetch_all", to="sales.orders", fail="bug")
    e = error(broken)
    assert (e.code, e.category) == ("VALUE_STREAM_FAILED", ErrorCategory.INVALID_INPUT)
    assert "ValueError" in e.message and SENTINEL not in as_json(broken)
    assert lake_table_artifacts(j) == [] and not (lake_folder(j) / "orders").exists()


def test_a_reader_from_the_runtime_is_written_in_batches(j):
    fed = ok(j.dispatch("feeder.feed", table="sales.fed"))
    assert (fed.report["rows"], fed.report["created"], fed.metrics["batches"]) == (6, True, 4)
    assert sorted(ok(read(j, "sales.fed")).value.column("id").to_pylist()) == list(range(6))
    assert lake_table_artifacts(j) == ["sales.fed"]


def test_a_dry_run_fed_a_reader_in_the_runtime_checks_the_table_and_writes_nothing(j):
    new = ok(j.dispatch("feeder.feed", table="sales.fed", dry_run=True)).report
    assert (new["dry_run"], new["version"], new["rows"], new["created"]) == (True, 0, 6, True)
    assert not (lake_folder(j) / "fed").exists() and lake_table_artifacts(j) == []
    ok(write(j, "sales.fed", orders()))
    again = ok(j.dispatch("feeder.feed", table="sales.fed", dry_run=True)).report
    assert (again["version"], again["rows"], again["created"]) == (1, 6, False)
    ok(write(j, "sales.other", pa.table({"code": pa.array(["a"])})))
    for dry_run in (True, False):  # other columns: the dry run refuses as the write does
        e = error(j.dispatch("feeder.feed", table="sales.other", dry_run=dry_run))
        assert (e.code, e.category) == ("SCHEMA_MISMATCH", ErrorCategory.INVALID_INPUT)
    assert ok(j.dispatch("dataset.show", table="sales.other")).report["version"] == 0


def test_a_child_write_that_is_a_dry_run_plans_no_register_and_no_write_path(j):
    assert [g.call.operation for g in plan(j, "feeder.feed", table="sales.fed").deferred] == [
        "artifacts.ensure"
    ]
    got = plan(j, "feeder.feed", table="sales.fed", probe=True)  # not a dry run itself
    assert got.deferred == ()
    (path,) = [a.call for a in got.answers if a.call.operation == "storage.path"]
    assert path.params["write"] is False  # a dry run is granted no write
    assert ok(j.dispatch("feeder.feed", table="sales.fed", probe=True)).report["dry_run"]
    assert lake_table_artifacts(j) == [] and not (lake_folder(j) / "fed").exists()


@pytest.mark.parametrize("ruled", [False, True])
def test_a_dry_run_says_of_no_table_that_the_job_wrote_to_it(j, monkeypatch, ruled):
    """What stops the job then would warn of rows that nobody wrote."""
    said: list[list[tuple[str, int | None]]] = []

    def look(request: Request) -> None:
        writes = read_writes(str(request.planned.temp))
        said.append([(one.table, one.version) for one in writes])

    monkeypatch.setattr(sys.modules[__name__], "AFTER_WRITE", [look])
    ok(write(j, "sales.fed", orders()))
    if ruled:
        ok(contract(j, "sales.fed", rules=[{"type": "not_null", "column": "id"}]))
    ok(j.dispatch("feeder.feed", table="sales.fed", dry_run=True))
    ok(j.dispatch("feeder.feed", table="sales.fed"))
    ok(j.dispatch("feeder.feed", table="sales.fed", dry_run=True))
    assert said == [[], [("sales.fed", 1)], []]


def test_runtimes_explain_lists_a_new_table_s_deferred_register(j):
    """`toft runtimes explain` plans a job as the executor would: its dataset.write child,
    and for a table that is not there yet the lake_table register main applies once the job
    is done (names only). An existing table, or a child write that is a dry run, has none."""

    def explained(**params: Any) -> dict[str, Any]:
        got = ok(j.dispatch("runtimes.explain", operation="feeder.feed", params=params))
        return dict(got.report)

    new = explained(table="sales.fed")
    assert (new["runs_in"], new["children"]) == ("runtime", ["dataset.write"])
    assert new["writes"] == ["artifacts.ensure"]
    assert "sales.fed" not in str(new)  # a param's value: never shown
    ok(write(j, "sales.orders", orders()))
    assert explained(table="sales.orders")["writes"] == []
    assert explained(table="sales.fed", probe=True)["writes"] == []
    assert len(lake_table_artifacts(j)) == 1  # sales.orders: explain registered none
    assert not (lake_folder(j) / "fed").exists()


def test_a_dry_run_call_whose_child_would_write_is_refused(j):
    with pytest.raises(HandlerError) as e:
        plan(j, "feeder.feed", table="sales.fed", dry_run=True)
    assert e.value.code == "DRY_RUN_CHILD_WRITES" and "dry_run=True" in e.value.hint
    assert plan(j, "feeder.feed", table="sales.fed", dry_run=True, probe=True).deferred == ()


def test_explaining_a_dry_run_call_whose_child_would_write_refuses_as_running_it_does(j):
    def explained(**params: Any) -> ExecutionResult:
        return j.dispatch("runtimes.explain", operation="feeder.feed", params=params)

    run = j.dispatch("feeder.feed", table="sales.fed", dry_run=True, careless=True)
    for res in (run, explained(table="sales.fed", dry_run=True, careless=True)):
        e = error(res)
        assert (e.code, e.category) == ("DRY_RUN_CHILD_WRITES", ErrorCategory.INVALID_INPUT)
    ok(explained(table="sales.fed", dry_run=True))  # one that passes it on
    ok(explained(table="sales.fed", careless=True))  # explaining is no dry run of the call


# -- a contract, in a job ------------------------------------------------------------------


@pytest.fixture
def kept(j):
    """`j` with sales.orders (ids 0 and 1), whose contract says no id comes twice."""
    ok(write(j, "sales.orders", orders()))
    ok(contract(j, rules=UNIQUE))
    return j


def test_a_job_s_write_keeps_the_table_s_contract(kept, in_runtime):
    answers = plan(kept, "feeder.fetch_all", to="sales.orders").answers
    asked = [a.call.operation for a in answers]
    assert asked.count("dataset.contract_rules") == 1  # the ticket has it: a job opens no catalog
    res = kept.dispatch("feeder.fetch_all", to="sales.orders")  # ids 0 to 5, over 0 and 1
    e = error(res)
    assert (e.code, e.category) == ("CONTRACT_FAILED", ErrorCategory.CONFLICT)
    assert e.message == "1 contract rule failed on sales.orders: rule 1 (unique): 2 violations"
    assert res.report["written"]["verdicts"][0]["violations"] == 2
    assert (res.metrics["rows"], res.metrics["failed"]) == (6, 1)
    assert shown(kept)["version"] == 0
    res = ok(kept.dispatch("feeder.fetch_all", to="sales.orders", mode="overwrite"))
    assert res.report["written"]["verdicts"][0]["passed"] is True
    assert (res.metrics["rows"], res.metrics["rules"], res.metrics["failed"]) == (6, 1, 0)
    assert in_runtime == [True, True] and shown(kept)["rows"] == 6


@pytest.fixture
def box() -> RemoteBox:
    """A remote box of files, for a shortcut: its rows are read by the files plugin."""
    remote = RemoteBox()
    remote.files = {"new.csv": b"id\n2\n3\n", "again.csv": b"id\n1\n2\n"}
    return remote


@pytest.fixture
def far(box) -> Iterator[Any]:
    """A session with a paged source and a remote box, and sales.ids (ids 0 and 1), whose
    contract says no id comes twice."""
    with inline_session(modules=(toft_dataset.MODULE, PAGED, box.module)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(session, "sales.orders", orders()))
        ok(write(session, "sales.ids", pa.table({"id": pa.array([0, 1], pa.int64())})))
        for table in ("sales.orders", "sales.ids"):
            ok(contract(session, table, rules=UNIQUE))
        yield session


def test_a_source_that_may_have_more_keeps_the_contract_to_its_last_page(far):
    """The write reads every page, the empty last one too, and tests them all."""
    res = far.dispatch("paged.fetch_all", to="sales.orders")  # ids 0 to 3, over 0 and 1
    assert error(res).code == "CONTRACT_FAILED"
    assert res.report["written"]["verdicts"][0]["violations"] == 2
    assert shown(far)["version"] == 0
    res = ok(far.dispatch("paged.fetch_all", start=2, to="sales.orders"))
    assert res.report["written"]["verdicts"][0]["passed"] is True
    assert (shown(far)["version"], shown(far)["rows"]) == (1, 6)


def test_a_remote_file_s_rows_keep_the_contract(far, box):
    """A shortcut's write is its file's read's: a child of a child, in one job."""
    res = far.dispatch("remote.fetch_all", name="again.csv", to="sales.ids")
    e = error(res)
    assert (e.code, box.downloaded) == ("CONTRACT_FAILED", ["again.csv"])
    assert "rule 1 (unique): 1 violation" in e.message
    assert shown(far, "sales.ids")["version"] == 0
    res = ok(far.dispatch("remote.fetch_all", name="new.csv", to="sales.ids"))
    assert res.report["written"]["verdicts"][0]["passed"] is True
    assert (shown(far, "sales.ids")["version"], shown(far, "sales.ids")["rows"]) == (1, 4)


def test_a_remote_file_s_write_is_refused_when_the_contract_changed_after_the_plan(
    far, box, monkeypatch
):
    real = box.matches

    def changed(name: str) -> list[str]:  # the download runs between the plan and the write
        ok(contract(far, "sales.ids", rules=[{"type": "row_count", "max": 2}]))
        return real(name)

    monkeypatch.setattr(box, "matches", changed)
    res = far.dispatch("remote.fetch_all", name="new.csv", to="sales.ids")
    assert error(res).code == "CONTRACT_CHANGED"
    assert shown(far, "sales.ids")["version"] == 0


@pytest.mark.parametrize(
    ("module", "table", "params"),
    [("paged", "sales.orders", {"start": 1}), ("remote", "sales.ids", {"name": "again.csv"})],
)
def test_a_cursor_s_batches_each_keep_the_contract(far, module, table, params):
    """A cursor (a shortcut gives its child's own) writes nothing itself: each batch the
    caller writes is a write of its own, its last one with no rows too."""
    with getattr(far, module).fetch_many(size=1, **params) as cur:
        e = error(write(far, table, cur.to_arrow()))  # id 1, which the table has
        assert e.code == "CONTRACT_FAILED" and shown(far, table)["version"] == 0
        while not cur.done:
            ok(write(far, table, cur.fetch_many()))
    assert shown(far, table)["rows"] == {"paged": 5, "remote": 3}[module]


def test_every_kind_of_rule_keeps_a_table_in_main_and_in_a_job(j):
    ok(write(j, "sales.people", orders(9)))
    ok(write(j, "sales.orders", orders()))
    rules = [
        {"type": "not_null", "column": "id"},
        {"type": "unique", "columns": ["id"]},
        {"type": "accepted_values", "column": "note", "values": ["x", "y"]},
        {"type": "range", "column": "id", "min": 0, "max": 9},
        {"type": "relationship", "column": "id", "to": "sales.people", "to_column": "id"},
        {"type": "sql", "sql": "SELECT * FROM data WHERE id < 0"},
        {"type": "row_count", "min": 1, "max": 9},
        {"type": "columns", "expect": ["id", "amt", "ts", "note"]},
        {"type": "columns", "expect": {"id": "integer"}},
        {"type": "expect", "expr": "id >= 0"},
    ]
    ok(contract(j, rules=rules))
    here = ok(write(j, "sales.orders", orders(), mode="overwrite"))
    job = ok(j.dispatch("feeder.fetch_all", to="sales.orders", mode="overwrite"))
    for report in (here.report, job.report["written"]):
        assert [v["type"] for v in report["verdicts"]] == [r["type"] for r in rules]
        assert all(v["passed"] for v in report["verdicts"])


def test_a_checked_source_that_fails_midway_fails_with_its_own_error(kept):
    for fail, code in (("error", "SOURCE_BROKE"), ("bug", "VALUE_STREAM_FAILED")):
        res = kept.dispatch("feeder.fetch_all", to="sales.orders", mode="overwrite", fail=fail)
        assert error(res).code == code and SENTINEL not in as_json(res)
    assert shown(kept)["version"] == 0


def test_a_job_whose_contract_cannot_be_read_never_starts(kept, in_runtime):
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = ?", (SENTINEL,))
    res = kept.dispatch("feeder.fetch_all", to="sales.orders")
    assert error(res).code == "CONTRACT_UNREADABLE" and SENTINEL not in as_json(res)
    # the rows' level is refused first, whatever the contract is
    secret = {"planned": "confidential", "level": "confidential"}
    e = error(kept.dispatch("feeder.fetch_all", to="sales.orders", **secret))
    assert e.code == "CLASSIFICATION_BLOCKED"
    assert in_runtime == [] and SENTINEL not in history(kept)


def test_a_table_dropped_after_the_plan_is_table_gone_in_the_job(kept, monkeypatch):
    """The plan found the table, so the job makes no new one in its place."""
    monkeypatch.setattr(
        sys.modules[__name__],
        "BEFORE_WRITE",
        [lambda: ok(kept.dispatch("dataset.drop", table="sales.orders"))],
    )
    assert error(kept.dispatch("feeder.feed", table="sales.orders")).code == "TABLE_GONE"
    assert not (lake_folder(kept) / "orders").exists()


def test_dataset_fetch_all_to_copies_a_table_in_main_in_many_batches():
    small = DatasetConfig(fetch_size=3, write_batch_rows=2)
    with inline_session(modules=(toft_dataset.MODULE,), dataset=small) as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(s, "sales.raw", orders(7)))
        ok(write(s, "sales.raw", orders(1)))
        res = ok(s.dispatch("dataset.fetch_all", table="sales.raw@0", to="sales.copy"))
        assert res.report["table"] == "sales.raw" and res.report["version"] == 0  # the source
        assert own(res.report["written"]) == {
            "table": "sales.copy",
            "version": 0,
            "rows": 7,
            "mode": "append",
            "created": True,
            "dry_run": False,
        }
        # read 3 rows at a time and cut to 2: 2 + 1, 2 + 1, 1
        assert (res.metrics["rows"], res.metrics["batches"]) == (7, 5)
        copy = ok(read(s, "sales.copy")).value
        assert sorted(copy.column("id").to_pylist()) == list(range(7))
        assert copy.schema.equals(orders(0).schema)


def test_a_lake_s_level_reaches_the_write_of_its_rows():
    """fetch_all(to=) tells its dataset.write child the source's level: confidential rows
    never land in an internal lake unless the call allows it."""
    with inline_session(modules=(toft_dataset.MODULE,)) as s:
        for scope in ("work/conf", "work/internal"):
            ok(s.dispatch("storage.create", scope=scope, kind="lake"))
        ok(s.dispatch("storage.mark", scope="work/conf", classification="confidential"))
        ok(write(s, "conf.t", orders(3)))
        refused = s.dispatch("dataset.fetch_all", table="conf.t", to="internal.t")
        e = error(refused)
        assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
        assert e.hint.startswith(
            "The rows are confidential because of lake conf, where they are read from."
        )
        assert "--allow-classification confidential" in e.hint
        assert refused.value is None and lake_table_artifacts(s) == ["conf.t"]
        assert error(s.dispatch("dataset.show", table="internal.t")).code == "TABLE_NOT_FOUND"
        res = ok(
            s.dispatch(
                "dataset.fetch_all",
                table="conf.t",
                to="internal.t",
                allow_classification="confidential",
            )
        )
        assert res.classification == "confidential" and res.value is None
        written = res.report["written"]
        assert (written["table"], written["rows"], written["created"]) == ("internal.t", 3, True)
        assert written["classification_override"] == {
            "value": "confidential",
            "scope": "internal",
            "allowed": "confidential",
        }
        back = ok(read(s, "internal.t"))
        assert back.value.equals(orders(3)) and back.classification == "internal"
        assert ok(s.dispatch("dataset.fetch_all", table="internal.t", to="conf.t")).ok
        # the rows' level is the calling operation's to give, never a person's
        e = error(write(s, "internal.t", orders(), classification="public"))
        assert e.code == "INVALID_PARAMS" and "classification" in e.message


@dataclass(frozen=True, kw_only=True)
class IntrudeParams(Params):
    scope: str = field(metadata={"help": "The lake's scope."})


class Intrude(Handler):
    """Ask for a write path into a lake while planning, as a plugin that is not its owner."""

    name = "intruder.write"
    module = "intruder"
    params_cls = IntrudeParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: IntrudeParams, planner: Planner) -> None:
        planner.ask("storage.path", scope=params.scope, relative="orders", write=True)

    def on_handle(self, request: Request) -> Outcome:
        raise AssertionError("a refused plan never runs")


INTRUDER = ModuleSpec("intruder", FetchConfig, (Intrude,))


def test_only_the_dataset_module_writes_inside_a_lake():
    with inline_session(modules=(toft_dataset.MODULE, INTRUDER)) as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        e = error(s.dispatch("intruder.write", scope="work/sales"))
        assert (e.code, e.category) == ("LAKE_READ_ONLY", ErrorCategory.PERMISSION)
        assert "dataset" in e.hint, e.hint
        assert not (lake_folder(s) / "orders").exists()


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    table: str
    written: bool = False


class Keep(Handler):
    """Register a table, as an operation does whose job wrote it and was stopped."""

    name = "keeper.keep"
    module = "keeper"
    params_cls = KeepParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        res = self.context.dispatch("dataset.register", table=p.table, written=p.written)
        return Outcome(report=dict(res.report), artifacts=res.artifacts)


def test_a_table_with_no_artifact_is_registered_for_the_operation_that_wrote_it(monkeypatch):
    def busy(self, *args, **kwargs):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "the catalog is busy", "Wait.")

    keeper = ModuleSpec("keeper", FetchConfig, (Keep,))
    with inline_session(modules=(toft_dataset.MODULE, keeper)) as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        with monkeypatch.context() as m:
            m.setattr(owners.Register, "run", busy)
            assert write(s, "sales.orders", orders(2)).status is Status.PARTIAL
        assert lake_table_artifacts(s) == []
        assert error(s.dispatch("dataset.register", table="sales.orders")).code == "CHILD_ONLY"
        made = ok(s.dispatch("keeper.keep", table="sales.orders"))
        assert lake_table_artifacts(s) == ["sales.orders"]
        again = ok(s.dispatch("keeper.keep", table="sales.orders", written=True))
        assert again.report == made.report
        # its run names the table only when that is asked for: no write that history has does
        assert (made.artifacts, again.artifacts) == ((), (made.report["artifact_id"],))
        lake_id = ok(s.dispatch("storage.show", scope="work/sales")).report["id"]
        got = ok(s.dispatch("artifacts.get", id=made.report["artifact_id"])).report
        assert got["tags"] == [f"lake-{lake_id}"]
        none = s.dispatch("keeper.keep", table="sales.order")
        assert error(none).code == "TABLE_NOT_FOUND"


def test_a_job_that_writes_to_a_lake_whose_folder_is_gone_reads_nothing_first(j, tmp_path):
    lake_folder(j).rename(tmp_path / "away")
    params = {"table": "sales.fed"}
    for res in (
        j.dispatch("runtimes.explain", operation="feeder.feed", params=params),
        j.dispatch("feeder.feed", **params),
    ):
        assert error(res).code == "LAKE_FOLDER_MISSING"
    assert not lake_folder(j).exists()
