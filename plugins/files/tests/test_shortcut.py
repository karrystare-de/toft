"""files' side of a shortcut (`toft.dispatch.shortcuts`): `files.fetch_*` of the file a
calling module's download kept in the call's own temp scope. A test module, `remote`,
downloads what the test gives it; the real readers read it."""

from __future__ import annotations

import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.contracts import Status
from toft.core.classification import Classification
from toft.core.params import Params
from toft.dispatch import FetchConfig, FetchHandler, Handler, ModuleSpec, Outcome, Planner, Request
from toft.dispatch.downloads import Delivery
from toft.dispatch.fetch import Ask
from toft.dispatch.files import FileTarget, ReadOptions
from toft.dispatch.shortcuts import RemoteFile
from toft.session import Session
from toft.testing import inline_session, plan_of


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata={"help": "The remote file."})


@dataclass(frozen=True, kw_only=True)
class GetParams(NameParams, FileTarget):
    allow_classification: Classification | None = field(default=None, metadata={"help": "-"})


class Get(Handler):
    name = "remote.download"
    module = "remote"
    params_cls = GetParams
    safety_tier = "S1"
    runs_in = "runtime"
    data: ClassVar[bytes] = b""
    got: ClassVar[int] = 0

    @classmethod
    def plan(cls, params: GetParams, planner: Planner) -> None:
        planner.download_targets(params, classification=Classification.CONFIDENTIAL)

    def on_handle(self, request: Request) -> Outcome:
        Get.got += 1
        delivery = Delivery(self.context, request, classification=Classification.CONFIDENTIAL)
        staged = delivery.staging()
        with staged.open("wb") as sink:
            sink.write(self.data)
        delivery.put(staged, request.params.name)
        return Outcome(report={"bytes": len(self.data)})


@dataclass(frozen=True, kw_only=True)
class FetchParams(NameParams, ReadOptions):
    pass


class Fetch(FetchHandler):
    """Read one remote file's rows."""

    module = "remote"
    source_cls = FetchParams

    def batches(self, params: Any, context: Any) -> Iterator[Any]:
        raise AssertionError("files reads it")

    @classmethod
    def remote_file(cls, params: FetchParams) -> RemoteFile:
        return RemoteFile(
            download="remote.download",
            source={"name": params.name},
            name=params.name,
            options=params,
        )

    @classmethod
    def planned_classification(cls, params: FetchParams, ask: Ask) -> Classification:
        return Classification.CONFIDENTIAL

    @classmethod
    def classification_origin(cls, params: FetchParams, ask: Ask) -> str:
        return "the remote box"


REMOTE = ModuleSpec("remote", FetchConfig, (Get, *Fetch.verbs()))


@pytest.fixture
def s(monkeypatch) -> Iterator[Session]:
    monkeypatch.setattr(Get, "got", 0)
    with inline_session(modules=(REMOTE,)) as session:
        yield session


def parquet(rows: list[dict[str, Any]]) -> bytes:
    sink = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), sink)
    return sink.getvalue()


@pytest.mark.parametrize(
    ("name", "data", "more"),
    [
        ("orders.csv", b"id;amount\n1;2.5\n", {"csv": {"delimiter": ";"}}),
        ("orders", b"id,amount\n1,2.5\n", {"format": "csv"}),
        ("orders.json", b'{"data": [{"id": 1, "amount": 2.5}]}', {"json": {"records": "data"}}),
        ("orders.jsonl", b'{"id": 1, "amount": 2.5}\n', {}),
        ("orders.parquet", parquet([{"id": 1, "amount": 2.5}]), {}),
        (
            "orders.xml",
            b"<a><o><id>1</id><amount>2.5</amount></o></a>",
            {"xml": {"records": "a/o"}},
        ),
    ],
)
def test_each_format_is_read_from_the_file_the_download_kept(s, monkeypatch, name, data, more):
    monkeypatch.setattr(Get, "data", data)
    res = s.dispatch("remote.fetch_all", name=name, **more)
    assert res.status is Status.SUCCESS, res.errors
    (row,) = res.value.to_pylist()
    assert (str(row["id"]), str(row["amount"])) == ("1", "2.5")
    assert res.classification == "confidential" and res.warnings == ()
    assert res.report["inputs"] == [{"path": name, "bytes": len(data)}]


def test_the_reader_s_feature_is_planned_for_the_runtime(s):
    plan = plan_of(s, "remote.fetch_all", name="orders.xlsx")
    assert plan.features == ("remote", "files", "files[excel]")
    assert plan.answers == ()  # nothing to look up: the file is not there yet


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"name": "orders.xls"}, "XLS_NOT_SUPPORTED"),
        ({"name": "orders.txt"}, "FORMAT_REQUIRED"),
        ({"name": "orders.xml"}, "INVALID_PARAMS"),  # no `records`
        ({"name": "orders.csv", "columns": ["id", "id"]}, "INVALID_PARAMS"),
        ({"name": "orders.csv", "json": {"records": "a"}}, "INVALID_PARAMS"),
    ],
)
def test_what_files_refuses_while_planning_downloads_nothing(s, params, code):
    res = s.dispatch("remote.fetch_all", **params)
    assert res.errors[0].code == code and Get.got == 0


def test_a_file_that_cannot_be_read_names_it_not_its_text(s, monkeypatch):
    monkeypatch.setattr(Get, "data", b"id,amount\n1,secret-9f2,extra\n")
    res = s.dispatch("remote.fetch_all", name="orders.csv")
    error = res.errors[0]
    assert "orders.csv" in error.message and "secret-9f2" not in str(res.errors)


def test_a_write_the_lake_refuses_says_what_set_the_level(s):
    s.dispatch("storage.create", scope="sales", kind="lake", classification="internal")
    res = s.dispatch("remote.fetch_all", name="orders.csv", to="sales.orders")
    error = res.errors[0]
    assert error.code == "CLASSIFICATION_BLOCKED" and "the remote box" in error.hint
    assert Get.got == 0
