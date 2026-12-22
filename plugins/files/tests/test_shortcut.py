"""files' side of a shortcut (`toft.dispatch.shortcuts`): `files.fetch_*` of the file a
calling module's download kept in the call's own temp scope. A test plugin (`RemoteBox`) downloads
what the test gives it; the real readers read it."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.contracts import Status
from toft.core.classification import Classification
from toft.session import Session
from toft.testing import RemoteBox, inline_session, plan_of


@pytest.fixture
def box() -> RemoteBox:
    return RemoteBox(Classification.CONFIDENTIAL)


@pytest.fixture
def s(box) -> Iterator[Session]:
    with inline_session(modules=(box.module,)) as session:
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
def test_each_format_is_read_from_the_file_the_download_kept(s, box, name, data, more):
    box.files[name] = data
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
def test_what_files_refuses_while_planning_downloads_nothing(s, box, params, code):
    res = s.dispatch("remote.fetch_all", **params)
    assert res.errors[0].code == code and box.downloaded == []


def test_a_file_that_cannot_be_read_names_it_not_its_text(s, box):
    box.files["orders.csv"] = b"id,amount\n1,secret-9f2,extra\n"
    res = s.dispatch("remote.fetch_all", name="orders.csv")
    error = res.errors[0]
    assert "orders.csv" in error.message and "secret-9f2" not in str(res.errors)


def test_a_write_the_lake_refuses_says_what_set_the_level(s, box):
    s.dispatch("storage.create", scope="sales", kind="lake", classification="internal")
    res = s.dispatch("remote.fetch_all", name="orders.csv", to="sales.orders")
    error = res.errors[0]
    assert error.code == "CLASSIFICATION_BLOCKED" and "the remote box" in error.hint
    assert box.downloaded == []
