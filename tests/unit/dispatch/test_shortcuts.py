"""Shortcuts (`toft.dispatch.shortcuts`): a fetch that is a child download into the call's own
temp scope, then a child `files.fetch_*` of the file. A test plugin (`toft.testing.RemoteBox`)
only names its download (`remote_file`); `files` here is a stand-in for the files plugin, which
main's light job lacks (the httpapi plugin's tests run a shortcut against the real one)."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from toft import modules
from toft.contracts import Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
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
from toft.dispatch.downloads import kept_file
from toft.dispatch.fetch import Ask
from toft.dispatch.files import FileSource
from toft.session import Session
from toft.testing import RemoteBox, inline_session, plan_of

INTERNAL = Classification.INTERNAL
CONFIDENTIAL = Classification.CONFIDENTIAL


@pytest.fixture(autouse=True)
def only_managing_modules(monkeypatch) -> None:
    """Main's modules without a plugin: core's tests run where none is installed, and the
    stand-in `files` and `dataset` would clash with the real ones (MODULE_EXISTS)."""
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)


# -- the stand-in files plugin ---------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ReadParams(FileSource):
    classification: Classification | None = field(default=None, metadata={"internal": True})
    level_from: str | None = field(default=None, metadata={"internal": True})


class FakeRead(FetchHandler):
    """Reads a CSV file a shortcut kept in the call's temp scope, five rows a batch."""

    module = "files"
    source_cls = ReadParams
    batches_read: ClassVar[int] = 0
    closed: ClassVar[int] = 0

    @classmethod
    def plan(cls, params: ReadParams, planner: Planner) -> None:
        params.check()
        assert planner.is_call_scope(params.scope)
        planner.feature(f"files[{params.source_format()}]")

    def batches(self, params: ReadParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        path = kept_file(self.request, params.scope, params.name)
        assert path is not None
        try:
            with path.open("rb") as file:
                table = pacsv.read_csv(file)
            for batch in table.to_batches(max_chunksize=5):
                FakeRead.batches_read += 1
                yield batch
        finally:
            FakeRead.closed += 1

    def source_report(self) -> Mapping[str, Any]:
        return {"format": "csv"}

    def source_classification(self, params: ReadParams) -> Classification | None:
        return params.classification

    @classmethod
    def planned_classification(cls, params: ReadParams, ask: Ask) -> Classification | None:
        return params.classification

    @classmethod
    def classification_origin(cls, params: ReadParams, ask: Ask) -> str | None:
        return params.level_from


def test_a_source_reads_rows_itself_or_names_a_remote_file():
    class Neither(FetchHandler):
        module = "box"

    with pytest.raises(TypeError, match="Neither has neither"):
        Neither.verbs()

    class OnlyRemote(Neither):
        @classmethod
        def remote_file(cls, params: Params) -> None:
            return None

    assert len(OnlyRemote.verbs()) == 3


FILES = ModuleSpec("files", FetchConfig, FakeRead.verbs())


# -- the test plugin, `remote` (toft.testing.RemoteBox) --------------------------------------


def csv_of(rows: int) -> bytes:
    return b"id\n" + b"".join(b"%d\n" % i for i in range(rows))


@pytest.fixture
def box() -> RemoteBox:
    remote = RemoteBox()
    remote.files = {"orders.csv": csv_of(3), "long.csv": csv_of(12), "orders": csv_of(3)}
    return remote


@pytest.fixture(autouse=True)
def _reset(monkeypatch) -> None:
    monkeypatch.setattr(FakeRead, "batches_read", 0)
    monkeypatch.setattr(FakeRead, "closed", 0)


@pytest.fixture
def s(box) -> Iterator[Session]:
    with inline_session(modules=(FILES, box.module)) as session:
        yield session


def ids(table: pa.Table) -> list[int]:
    return table.column("id").to_pylist()


def temp_scopes() -> list[str]:
    """Every call's temp scope left in the tenant."""
    folder = toft_home() / "tenants" / "t" / "temp" / "scopes"
    return [p.name for p in folder.iterdir()] if folder.is_dir() else []


# -- the three verbs -------------------------------------------------------------------------


def test_fetch_all_is_a_child_download_then_a_child_files_fetch_all(s, stored_runs):
    res = s.dispatch("remote.fetch_all", name="orders.csv")
    assert res.status is Status.SUCCESS, res.errors
    assert ids(res.value) == [0, 1, 2]
    (got,) = stored_runs("remote.download")
    (read,) = stored_runs("files.fetch_all")
    assert got["parent_run_id"] == read["parent_run_id"] == res.run_id
    assert (got["caller"], read["caller"]) == ("remote", "remote")
    into, source = json.loads(got["params_json"]), json.loads(read["params_json"])
    assert into["to_scope"] == source["scope"]  # the call's own temp scope
    assert into["to_name"] == source["name"] == "orders.csv"
    assert res.report["files_read"] == 1 and res.report["format"] == "csv"  # both children's
    assert "dry_run" not in res.report
    assert res.metrics["rows"] == 3
    assert temp_scopes() == []  # the file is gone with the call


def test_fetch_one_reads_the_first_row_and_closes_the_file(s):
    res = s.dispatch("remote.fetch_one", name="orders.csv")
    assert ids(res.value) == [0] and FakeRead.closed == 1
    assert temp_scopes() == []


def test_fetch_many_hands_on_the_file_s_cursor_and_keeps_it_until_it_closes(s, box, stored_runs):
    cur = s.remote.fetch_many(name="long.csv", size=5)
    assert ids(cur.to_arrow()) == [0, 1, 2, 3, 4]
    assert len(temp_scopes()) == 1 and FakeRead.closed == 0
    assert FakeRead.batches_read < 4  # read as it is asked for
    assert ids(cur.fetch_many()) == [5, 6, 7, 8, 9]
    assert ids(cur.fetch_many()) == [10, 11]
    assert FakeRead.closed == 1 and temp_scopes() == []
    (run,) = stored_runs("remote.fetch_many")
    assert run["status"] == "success" and box.downloaded == ["long.csv"]  # one download
    (child,) = stored_runs("files.fetch_many")
    assert child["parent_run_id"] == run["id"]


def test_a_cursor_closed_early_gives_its_temp_scope_back(s):
    cur = s.remote.fetch_many(name="long.csv", size=5)
    cur.close()
    assert FakeRead.closed == 1 and temp_scopes() == []


def test_the_calling_module_s_config_sets_the_limits_not_the_files_one(box):
    mine, theirs = FetchConfig(max_rows=4, fetch_size=2), FetchConfig(max_rows=9, fetch_size=9)
    with inline_session(modules=(FILES, box.module), remote=mine, files=theirs) as s:
        res = s.dispatch("remote.fetch_all", name="long.csv")
        assert res.status is Status.PARTIAL and ids(res.value) == [0, 1, 2, 3]
        (warning,) = res.warnings
        assert warning.code == "TRUNCATED" and "remote.fetch_all" in warning.message
        assert "remote.fetch_many" in warning.hint and "files." not in warning.hint
        assert ids(s.dispatch("remote.fetch_all", name="long.csv", max_rows=2).value) == [0, 1]
        cur = s.remote.fetch_many(name="long.csv")
        assert ids(cur.to_arrow()) == [0, 1]
        cur.close()


def test_fetch_all_to_writes_the_file_s_rows_at_the_source_s_level(box, lake_write, lake_module):
    box.level = CONFIDENTIAL
    with inline_session(modules=(FILES, box.module, lake_module)) as s:
        res = s.dispatch(
            "remote.fetch_all", name="orders.csv", to="sales.orders", mode="merge", keys=["id"]
        )
        assert res.status is Status.SUCCESS, res.errors
    (write,) = lake_write.writes
    assert (write["table"], write["mode"], write["keys"]) == ("sales.orders", "merge", ("id",))
    assert (write["classification"], write["level_from"]) == (CONFIDENTIAL, "the remote box")
    assert write["rows"] == 3 and res.report["written"]["rows"] == 3 and res.value is None


class Keep(Handler):
    """Keep two rows of a remote file as a Parquet file in this job's temp scope."""

    name = "keep.rows"
    module = "keep"
    safety_tier = "S0"
    runs_in = "runtime"
    asks: ClassVar[dict[str, Any]] = {
        "name": "long.csv",
        "max_rows": 2,
        "to_parquet": "rows.parquet",
    }

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("remote.fetch_all", **cls.asks)

    def on_handle(self, request: Request) -> Outcome:
        with own_temp(self.context, request) as temp:
            res = self.context.dispatch("remote.fetch_all", **self.asks)
            with (temp.folder / "rows.parquet").open("rb") as file:
                rows = pq.read_table(file)
        report = {"ids": ids(rows), "value": res.value is not None, "level": res.classification}
        return Outcome(res.status, report, res.warnings, res.errors)


def test_a_file_s_rows_can_be_kept_for_the_job_that_asked_for_them(box):
    box.level = CONFIDENTIAL
    keep = ModuleSpec("keep", ModuleConfig, (Keep,))
    with inline_session(modules=(FILES, box.module, keep)) as s:
        res = s.dispatch("keep.rows")
    assert res.status is Status.SUCCESS and res.warnings == (), res.errors
    assert res.report["ids"] == [0, 1] and res.report["value"] is False
    assert res.report["level"] == "confidential" and FakeRead.closed == 1


class KeepTwo(Handler):
    """Keep the rows of a remote file twice, in two Parquet files of this job's temp scope."""

    name = "keep.two"
    module = "keep"
    safety_tier = "S0"
    runs_in = "runtime"
    asks = tuple({**Keep.asks, "to_parquet": f"{n}.parquet"} for n in ("one", "two"))

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        for one in cls.asks:
            planner.child("remote.fetch_all", **one)

    def on_handle(self, request: Request) -> Outcome:
        done = [self.context.dispatch("remote.fetch_all", **one) for one in self.asks]
        with own_temp(self.context, request) as temp:
            made = sorted(p.name for p in Path(temp.folder.os_path_to_read()).iterdir())
        return Outcome(report={"rows": [res.metrics["rows"] for res in done], "files": made})


def test_two_downloads_of_one_job_do_not_take_each_other_s_place(box):
    keep = ModuleSpec("keep", ModuleConfig, (KeepTwo,))
    with inline_session(modules=(FILES, box.module, keep)) as s:
        res = s.dispatch("keep.two")
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["rows"] == [2, 2]
    kept = {"one.long.csv", "one.parquet", "two.long.csv", "two.parquet"}
    assert kept <= set(res.report["files"])


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all"])
def test_a_shortcut_s_rows_carry_the_level_of_their_source(s, box, verb):
    box.level = CONFIDENTIAL
    assert s.dispatch(f"remote.{verb}", name="orders.csv").classification == "confidential"


# -- what main refuses while planning --------------------------------------------------------


def test_the_plan_holds_both_children_and_no_write(s):
    plan = plan_of(s, "remote.fetch_all", name="orders.csv")
    assert [c.operation for c in plan.children] == ["remote.download", "files.fetch_all"]
    assert plan.features == ("remote", "files", "files[csv]") and plan.deferred == ()


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"name": "orders"}, "FORMAT_REQUIRED"),
        ({"name": "orders.csv", "excel": {"sheet": "Q1"}}, "INVALID_PARAMS"),
        ({"name": "orders.csv", "csv": {"delimeter": ";"}}, "INVALID_CONFIG"),
        ({"name": "refused.csv"}, "REMOTE_REFUSED"),  # the download's own refusal
        ({"name": "orders.csv", "max_rows": 0}, "INVALID_PARAMS"),
        ({"name": "CON"}, "INVALID_NAME"),
    ],
)
def test_a_shortcut_that_cannot_be_read_downloads_nothing(s, box, stored_runs, params, code):
    res = s.dispatch("remote.fetch_all", **params)
    assert res.errors[0].code == code and res.errors[0].hint
    assert box.downloaded == [] and stored_runs("remote.download") == []


def test_the_format_can_be_given_for_a_name_that_says_none(s):
    assert ids(s.dispatch("remote.fetch_all", name="orders", format="csv").value) == [0, 1, 2]


def test_a_write_refused_while_planning_downloads_nothing(box, lake_module):
    with inline_session(modules=(FILES, box.module, lake_module)) as s:
        res = s.dispatch("remote.fetch_all", name="orders.csv", to="nowhere.orders")
    assert res.errors[0].code == "LAKE_NOT_FOUND" and box.downloaded == []


def test_a_shortcut_without_the_files_plugin_says_what_it_needs(box):
    with inline_session(modules=(box.module,)) as s:
        res = s.dispatch("remote.fetch_all", name="orders.csv")
    error = res.errors[0]
    assert error.code == "NEEDS_FILES" and "remote.download" in error.hint
    assert box.downloaded == []


def test_explain_names_both_children_and_makes_nothing(s, box):
    report = s.dispatch(
        "runtimes.explain", operation="remote.fetch_all", params={"name": "orders.csv"}
    ).raise_for_error()
    assert "remote.download" in str(report.report) and "files.fetch_all" in str(report.report)
    assert box.downloaded == [] and temp_scopes() == []


# -- one file ---------------------------------------------------------------------------------


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_more_than_one_match_is_multiple_files_before_any_is_downloaded(s, box, verb):
    box.files = {"o_1.csv": csv_of(1), "o_2.csv": csv_of(1)}
    res = s.dispatch(f"remote.{verb}", name="o_*.csv")
    error = res.errors[0]
    assert error.code == "MULTIPLE_FILES" and res.status is Status.FAILED
    assert "o_1.csv, o_2.csv" in error.message
    assert "remote.download" in error.hint and "files.fetch_" in error.hint
    assert box.downloaded == [] and temp_scopes() == []


def test_multiple_files_lists_a_few_names_and_counts_the_rest(s, box):
    box.files = {f"o_{i:04}.csv": b"" for i in range(500)}
    error = s.dispatch("remote.fetch_all", name="o_*.csv").errors[0]
    assert "500 files" in error.message and "480 more" in error.message
    assert len(error.message) < 1000


def test_a_file_that_is_not_there_is_the_download_s_refusal(s, box):
    error = s.dispatch("remote.fetch_all", name="gone.csv").errors[0]
    assert error.code == "REMOTE_NOT_FOUND" and box.downloaded == [] and temp_scopes() == []


def test_a_dry_run_downloads_nothing_and_says_where_each_would_go(s, box):
    s.dispatch("storage.create", scope="pub").raise_for_error()
    res = s.dispatch("remote.download", name="o*.csv", to_scope="pub", to_dir="in", dry_run=True)
    assert res.raise_for_error().report["would_write"] == [
        {"source": "orders.csv", "to_scope": "pub", "to_dir": "in", "to_name": "orders.csv"}
    ]
    assert box.downloaded == []


def test_a_plain_download_takes_every_match(s, box):
    box.files = {"o_1.csv": csv_of(3), "o_2.csv": csv_of(3)}
    s.dispatch("storage.create", scope="pub").raise_for_error()
    res = s.dispatch("remote.download", name="o_*.csv", to_scope="pub")
    assert res.status is Status.SUCCESS, res.errors
    rows = {f["to_name"]: f for f in res.report["files"]}
    assert set(rows) == {"o_1.csv", "o_2.csv"} and rows["o_1.csv"]["size"] == 9
    assert len(rows["o_1.csv"]["sha256"]) == 64 and rows["o_1.csv"]["source"] == "o_1.csv"


@pytest.mark.parametrize("name", ["{date}.csv", "o[1].csv", "a:b.csv", "x/y.csv"])
def test_a_remote_name_is_kept_under_a_plain_one(s, box, stored_runs, name):
    """A remote name is no template and no pattern, and its folder is not the temp scope's."""
    box.files = {name: csv_of(3)}
    assert ids(s.dispatch("remote.fetch_all", name=name).value) == [0, 1, 2]
    (read,) = stored_runs("files.fetch_all")
    kept = json.loads(read["params_json"])["name"]
    assert kept.endswith(".csv") and not set(kept) & set("{}[]:/")


# -- a file is only ever the call's own ------------------------------------------------------


class Nosy(Handler):
    """Asks for a scope's file as a shortcut's (`kept_file`)."""

    name = "nosy.look"
    module = "nosy"
    params_cls = Params
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"found": kept_file(request, "pub", "a.csv") is not None})


def test_kept_file_is_the_call_s_own_temp_scope_only():
    with inline_session(modules=(ModuleSpec("nosy", ModuleConfig, (Nosy,)),)) as s:
        assert s.dispatch("nosy.look").raise_for_error().report["found"] is False


# -- the level a scope takes ------------------------------------------------------------------


def test_a_download_its_scope_would_refuse_is_refused_while_planning(s, box):
    s.dispatch("storage.create", scope="pub", classification="internal").raise_for_error()
    box.level = CONFIDENTIAL
    res = s.dispatch("remote.download", name="a.csv", to_scope="pub")
    error = res.errors[0]
    assert error.code == "CLASSIFICATION_BLOCKED" and box.downloaded == []
    assert error.hint.startswith("The files are confidential because of the remote box. ")
    allowed = s.dispatch(
        "remote.download", name="orders.csv", to_scope="pub", allow_classification="confidential"
    )
    assert allowed.status is Status.SUCCESS, allowed.errors
