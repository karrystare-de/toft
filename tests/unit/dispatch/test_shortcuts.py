"""Shortcuts (`toft.dispatch.shortcuts`): a fetch that is a child download into the call's own
temp scope, then a child `files.fetch_*` of the file. A test plugin, `remote`, only names its
download (`remote_file`); `files` here is a stand-in for the files plugin, which main's light
job lacks (the httpapi plugin's tests run a shortcut against the real one)."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from toft import modules
from toft.contracts import Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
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
from toft.dispatch.downloads import Delivery, kept_file
from toft.dispatch.fetch import Ask
from toft.dispatch.files import FileSource, FileTarget, ReadOptions
from toft.dispatch.shortcuts import RemoteFile
from toft.session import Session
from toft.testing import inline_session, plan_of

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


FILES = ModuleSpec("files", FetchConfig, FakeRead.verbs())


# -- the test plugin, `remote` ---------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RemoteParams(Params):
    name: str = field(metadata={"help": "The remote file, or a pattern."})
    matches: tuple[str, ...] = field(default=(), metadata={"help": "The files it matches."})
    rows: int = field(default=3, metadata={"help": "How many rows each file has."})


@dataclass(frozen=True, kw_only=True)
class GetParams(RemoteParams, FileTarget):
    allow_classification: Classification | None = field(default=None, metadata={"help": "-"})


class Get(Handler):
    """Download the remote files `name` matches."""

    name = "remote.download"
    module = "remote"
    params_cls = GetParams
    safety_tier = "S1"
    runs_in = "runtime"
    level: ClassVar[Classification] = INTERNAL
    fetched: ClassVar[list[str]] = []

    @classmethod
    def plan(cls, params: GetParams, planner: Planner) -> None:
        if params.name == "refused.csv":
            raise HandlerError(ErrorCategory.INVALID_INPUT, "REMOTE_REFUSED", "no", "Another.")
        planner.download_targets(params, classification=cls.level, level_from="remote box")

    def on_handle(self, request: Request) -> Outcome:
        p: GetParams = request.params
        if p.dry_run:
            return Outcome(report={"dry_run": True})
        names = p.matches or (p.name,)
        delivery = Delivery(self.context, request, classification=self.level)
        delivery.refuse_many(names)
        for name in names:
            self.fetched.append(name)
            staged = delivery.staging()
            with staged.open("wb") as sink:
                sink.write(b"id\n" + b"".join(b"%d\n" % i for i in range(p.rows)))
            delivery.put(staged, name)
        return Outcome(report={"files_read": len(names), "dry_run": False}, metrics={"sent": 7})


@dataclass(frozen=True, kw_only=True)
class ShortcutParams(RemoteParams, ReadOptions):
    pass


class RemoteFetch(FetchHandler):
    """Read one remote file's rows."""

    module = "remote"
    source_cls = ShortcutParams

    def batches(self, params: ShortcutParams, context: HandlerContext) -> Iterator[Any]:
        raise AssertionError("a shortcut reads its file with files.fetch_*")

    @classmethod
    def remote_file(cls, params: ShortcutParams) -> RemoteFile | None:
        source = {"name": params.name, "matches": params.matches, "rows": params.rows}
        return RemoteFile(
            download="remote.download", source=source, name=params.name, options=params
        )

    @classmethod
    def planned_classification(cls, params: ShortcutParams, ask: Ask) -> Classification | None:
        return Get.level

    @classmethod
    def classification_origin(cls, params: ShortcutParams, ask: Ask) -> str | None:
        return "remote box"


REMOTE = ModuleSpec("remote", FetchConfig, (Get, *RemoteFetch.verbs()))


@pytest.fixture(autouse=True)
def _reset(monkeypatch) -> None:
    monkeypatch.setattr(Get, "fetched", [])
    monkeypatch.setattr(Get, "level", INTERNAL)
    monkeypatch.setattr(FakeRead, "batches_read", 0)
    monkeypatch.setattr(FakeRead, "closed", 0)


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(FILES, REMOTE)) as session:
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


def test_fetch_many_hands_on_the_file_s_cursor_and_keeps_the_file_until_it_closes(s, stored_runs):
    cur = s.remote.fetch_many(name="orders.csv", rows=12, size=5)
    assert ids(cur.to_arrow()) == [0, 1, 2, 3, 4]
    assert len(temp_scopes()) == 1 and FakeRead.closed == 0
    assert FakeRead.batches_read < 4  # read as it is asked for
    assert ids(cur.fetch_many()) == [5, 6, 7, 8, 9]
    assert ids(cur.fetch_many()) == [10, 11]
    assert FakeRead.closed == 1 and temp_scopes() == []
    (run,) = stored_runs("remote.fetch_many")
    assert run["status"] == "success" and Get.fetched == ["orders.csv"]  # one download
    (child,) = stored_runs("files.fetch_many")
    assert child["parent_run_id"] == run["id"]


def test_a_cursor_closed_early_gives_its_temp_scope_back(s):
    cur = s.remote.fetch_many(name="orders.csv", rows=12, size=5)
    cur.close()
    assert FakeRead.closed == 1 and temp_scopes() == []


def test_the_calling_module_s_config_sets_the_limits_not_the_files_one():
    mine, theirs = FetchConfig(max_rows=4, fetch_size=2), FetchConfig(max_rows=9, fetch_size=9)
    with inline_session(modules=(FILES, REMOTE), remote=mine, files=theirs) as s:
        res = s.dispatch("remote.fetch_all", name="orders.csv", rows=6)
        assert res.status is Status.PARTIAL and ids(res.value) == [0, 1, 2, 3]
        (warning,) = res.warnings
        assert warning.code == "TRUNCATED" and "remote.fetch_all" in warning.message
        assert "remote.fetch_many" in warning.hint and "files." not in warning.hint
        assert ids(s.dispatch("remote.fetch_all", name="orders.csv", max_rows=2).value) == [0, 1]
        cur = s.remote.fetch_many(name="orders.csv", rows=6)
        assert ids(cur.to_arrow()) == [0, 1]
        cur.close()


def test_fetch_all_to_writes_the_file_s_rows_at_the_source_s_level(lake_write, lake_module):
    Get.level = CONFIDENTIAL
    with inline_session(modules=(FILES, REMOTE, lake_module)) as s:
        res = s.dispatch(
            "remote.fetch_all", name="orders.csv", to="sales.orders", mode="merge", keys=["id"]
        )
        assert res.status is Status.SUCCESS, res.errors
    (write,) = lake_write.writes
    assert (write["table"], write["mode"], write["keys"]) == ("sales.orders", "merge", ("id",))
    assert (write["classification"], write["level_from"]) == (CONFIDENTIAL, "remote box")
    assert write["rows"] == 3 and res.report["written"]["rows"] == 3 and res.value is None


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all"])
def test_a_shortcut_s_rows_carry_the_level_of_their_source(s, verb):
    Get.level = CONFIDENTIAL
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
def test_a_shortcut_that_cannot_be_read_downloads_nothing(s, stored_runs, params, code):
    res = s.dispatch("remote.fetch_all", **params)
    assert res.errors[0].code == code and res.errors[0].hint
    assert Get.fetched == [] and stored_runs("remote.download") == []


def test_the_format_can_be_given_for_a_name_that_says_none(s):
    assert ids(s.dispatch("remote.fetch_all", name="orders", format="csv").value) == [0, 1, 2]


def test_a_write_refused_while_planning_downloads_nothing(lake_module):
    with inline_session(modules=(FILES, REMOTE, lake_module)) as s:
        res = s.dispatch("remote.fetch_all", name="orders.csv", to="nowhere.orders")
    assert res.errors[0].code == "LAKE_NOT_FOUND" and Get.fetched == []


def test_a_shortcut_without_the_files_plugin_says_what_it_needs():
    with inline_session(modules=(REMOTE,)) as s:
        res = s.dispatch("remote.fetch_all", name="orders.csv")
    error = res.errors[0]
    assert error.code == "NEEDS_FILES" and "remote.download" in error.hint
    assert Get.fetched == []


def test_explain_names_both_children_and_makes_nothing(s):
    report = s.dispatch(
        "runtimes.explain", operation="remote.fetch_all", params={"name": "orders.csv"}
    ).raise_for_error()
    assert "remote.download" in str(report.report) and "files.fetch_all" in str(report.report)
    assert Get.fetched == [] and temp_scopes() == []


# -- one file ---------------------------------------------------------------------------------


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_more_than_one_match_is_multiple_files_before_any_is_downloaded(s, verb):
    res = s.dispatch(f"remote.{verb}", name="o_*.csv", matches=("o_1.csv", "o_2.csv"))
    error = res.errors[0]
    assert error.code == "MULTIPLE_FILES" and res.status is Status.FAILED
    assert "o_1.csv, o_2.csv" in error.message
    assert "remote.download" in error.hint and "files.fetch_" in error.hint
    assert Get.fetched == [] and temp_scopes() == []


def test_multiple_files_lists_a_few_names_and_counts_the_rest(s):
    names = tuple(f"o_{i:04}.csv" for i in range(500))
    error = s.dispatch("remote.fetch_all", name="o_*.csv", matches=names).errors[0]
    assert "500 files" in error.message and "480 more" in error.message
    assert len(error.message) < 1000


def test_a_plain_download_takes_every_match(s):
    s.dispatch("storage.create", scope="pub").raise_for_error()
    res = s.dispatch(
        "remote.download", name="o_*.csv", matches=("o_1.csv", "o_2.csv"), to_scope="pub"
    )
    assert res.status is Status.SUCCESS, res.errors
    rows = {f["to_name"]: f for f in res.report["files"]}
    assert set(rows) == {"o_1.csv", "o_2.csv"} and rows["o_1.csv"]["size"] == 9
    assert len(rows["o_1.csv"]["sha256"]) == 64 and rows["o_1.csv"]["source"] == "o_1.csv"


@pytest.mark.parametrize("name", ["{date}.csv", "o[1].csv", "a:b.csv", "x/y.csv"])
def test_a_remote_name_is_kept_under_a_plain_one(s, stored_runs, name):
    """A remote name is no template and no pattern, and its folder is not the temp scope's."""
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


def test_a_download_its_scope_would_refuse_is_refused_while_planning(s, stored_runs):
    s.dispatch("storage.create", scope="pub", classification="internal").raise_for_error()
    Get.level = CONFIDENTIAL
    res = s.dispatch("remote.download", name="a.csv", to_scope="pub")
    error = res.errors[0]
    assert error.code == "CLASSIFICATION_BLOCKED" and Get.fetched == []
    assert error.hint.startswith("The files are confidential because of remote box. ")
    allowed = s.dispatch(
        "remote.download", name="a.csv", to_scope="pub", allow_classification="confidential"
    )
    assert allowed.status is Status.SUCCESS, allowed.errors
