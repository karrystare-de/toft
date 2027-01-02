"""The dataset plugin's writes and reads in main, through the Dispatcher: write, the fetch
verbs, show and history (ADR 0004: no runtime is made or used for them)."""

from __future__ import annotations

import dataclasses
import datetime as dt
import decimal
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import deltalake
import pyarrow as pa
import pytest

import toft_dataset
from toft.artifacts import owners
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Dispatcher, NullRunStore
from toft.testing import plan_of
from toft_dataset import handlers
from toft_dataset.types.delta import tables as delta_tables

from .conftest import (
    artifact_ids,
    as_json,
    error,
    lake_folder,
    lake_id,
    lake_table_artifacts,
    ok,
    orders,
    own,
    read,
    write,
)

SENTINEL = "ROW-SENTINEL-91c2"


def test_the_plugin_registers_its_operations_with_whole_sentences_of_help():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_dataset.MODULE)
    ops = {o.name: o for o in d.operations()}
    assert set(ops) == {
        "dataset.write",
        "dataset.write_query",
        "dataset.register",
        "dataset.show",
        "dataset.history",
        "dataset.fetch_one",
        "dataset.fetch_many",
        "dataset.fetch_all",
        "dataset.tables",
        "dataset.drop",
        "dataset.restore",
        "dataset.stats",
        "dataset.check",
        "dataset.reconcile",
        "dataset.read_rules",
        "dataset.annotate",
        "dataset.contract",
        "dataset.contract_rules",
        "dataset.rule_query",
        "dataset.doctor",
        "dataset.inspect_tables",
        "dataset.facts",
        "dataset.columns",
        "dataset.contracts",
        "dataset.newest",
        "dataset.needs_runs",
        "dataset.download",
        "dataset.whereabouts",
        "dataset.tally",
    }
    # main reads and writes lake tables, a cursor and a file of one included, and keeps their
    # contracts
    assert {n for n, o in ops.items() if o.runs_in == "runtime"} == {
        "dataset.stats",
        "dataset.check",
        "dataset.reconcile",
        "dataset.inspect_tables",
    }
    assert [n for n, o in ops.items() if not o.help.endswith(".")] == []
    tiers = {n: o.safety_tier for n, o in ops.items() if o.safety_tier != "S0"}
    changes = ("write", "write_query", "register", "drop", "restore", "annotate", "contract")
    assert tiers == {f"dataset.{op}": "S1" for op in (*changes, "download")}
    # a job runs the lake write and reads itself, as granted children; a rules file is read
    # in main (dataset.read_rules), never in a runtime
    handler = d.handler_for
    assert {n for n in ops if handler(n).child_in_runtime} == {
        "dataset.write",
        "dataset.write_query",
        "dataset.fetch_one",
        "dataset.fetch_many",  # refused all the same: a child opens no cursor
        "dataset.fetch_all",
    }
    spec = toft_dataset.MODULE
    assert (spec.owns_scope, spec.artifact_types) == (False, ("lake_table",))
    assert spec.config_cls.__name__ == "DatasetConfig"


def test_each_commit_carries_its_run_id(s):
    runs = [ok(write(s, "sales.orders", orders())).run_id for _ in range(2)]
    versions = ok(s.dispatch("dataset.history", table="sales.orders")).report["versions"]
    assert [v["run_id"] for v in versions] == runs[::-1]


def test_params_are_typed_and_the_write_needs_its_value():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_dataset.MODULE)
    write_params = d.handler_for("dataset.write").params_cls
    names = [f.name for f in dataclasses.fields(write_params)]
    assert names == [
        "table",
        "mode",
        "keys",
        "dry_run",
        "allow_classification",
        "classification",
        "level_from",
        "onto",
        "onto_id",
        "parquet",
    ]
    for internal in dataclasses.fields(write_params)[-5:]:  # callers only
        assert internal.metadata["internal"] is True, internal.name
    (info,) = [o for o in d.operations() if o.name == "dataset.write"]
    assert "s.dataset.write(" in info.value_required
    assert "RecordBatchReader" in d.handler_for("dataset.write").__doc__


def test_a_write_without_rows_is_refused_before_it_runs(s, monkeypatch):
    """The CLI never has rows to give dataset.write: main refuses the call before the handler
    runs, and records no run, and says how to write instead."""

    def ran(self, request):
        raise AssertionError("the write ran")

    monkeypatch.setattr(handlers.Write, "on_handle", ran)
    res = write(s, "sales.orders", None)
    e = error(res)
    assert (e.code, e.category) == ("VALUE_REQUIRED", ErrorCategory.INVALID_INPUT)
    assert "s.dataset.write('sales.orders', value=table)" in e.hint
    assert "toft dataset fetch-all sales.raw --to sales.orders" in e.hint
    assert error(s.dispatch("runs.show", run_id=res.run_id)).code == "RUN_NOT_FOUND"


def test_a_new_table_is_registered_and_its_artifact_tagged_with_its_lake_id(s):
    """The artifact is named alias.table, which an alias change leaves behind; its tag
    `lake-<scope id>` names the lake whatever its alias."""
    lake_id = ok(s.dispatch("storage.show", scope="work/sales")).report["id"]
    first = ok(write(s, "sales.orders", orders()))
    assert first.report["created"] is True and "effects" not in first.report  # main's own
    assert lake_table_artifacts(s) == ["sales.orders"]
    got = ok(s.dispatch("artifacts.get", id=artifact_ids(s)["sales.orders"])).report
    assert got["tags"] == [f"lake-{lake_id}"]
    assert first.artifacts == (got["id"],)  # what @last finds
    second = ok(write(s, "sales.orders", orders()))
    assert second.report["created"] is False and second.artifacts == (got["id"],)
    # a name that holds another (find matches a part of a name) is still a new table
    assert ok(write(s, "sales.order", orders())).report["created"] is True
    assert lake_table_artifacts(s) == ["sales.order", "sales.orders"]
    dry = ok(write(s, "sales.new", orders(), dry_run=True))
    assert dry.report["created"] is True and not dry.artifacts  # it wrote nothing
    assert "sales.new" not in lake_table_artifacts(s)


def test_a_written_table_whose_registration_fails_says_what_was_written(s, monkeypatch):
    """The commit can't be undone: the call names the version it made, beside the error. As in
    test_manage.py, one operation's `run` stands in for a busy catalog."""

    def busy(self, *args, **kwargs):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "the catalog is busy", "Wait.")

    with monkeypatch.context() as m:
        m.setattr(owners.Register, "run", busy)
        res = write(s, "sales.orders", orders())
    assert res.status is Status.PARTIAL and not res.artifacts
    assert dict(res.report) == {
        "table": "sales.orders",
        "table_id": f"{lake_id(s)}/orders",
        "version": 0,
        "rows": 2,
        "mode": "append",
        "created": False,
        "dry_run": False,
    }
    (e,) = res.errors
    assert (e.code, e.category) == ("CATALOG_BUSY", ErrorCategory.RESOURCE)
    assert e.message.startswith("sales.orders was written, but its artifact was not registered")
    assert "next write" in e.hint
    assert ok(read(s, "sales.orders")).value.num_rows == 2 and not lake_table_artifacts(s)
    again = ok(write(s, "sales.orders", orders()))  # as the hint says
    assert again.report["created"] is True and lake_table_artifacts(s) == ["sales.orders"]


def test_the_later_of_two_first_writes_takes_the_artifact_that_is_there(s):
    """Each found no artifact as it began; the second one's rows come once the first is done."""
    early = []

    def batches():
        early.append(write(s, "sales.orders", orders()))
        yield from orders().to_batches()

    late = write(s, "sales.orders", pa.RecordBatchReader.from_batches(orders().schema, batches()))
    first = ok(early[0])
    assert first.report["created"] is True and ok(late).report["created"] is False
    assert late.artifacts == first.artifacts != ()
    assert {first.report["version"], late.report["version"]} == {0, 1}
    assert ok(read(s, "sales.orders")).value.num_rows == 4


def before_and_after(report: Any) -> tuple[int | None, int | None]:
    return report.get("rows_before"), report.get("rows_after")


def test_an_append_says_how_many_rows_the_table_had_and_has(s):
    """The same fetch twice doubles the rows, and its report said only how many it wrote."""
    first = ok(write(s, "sales.orders", orders()))
    assert before_and_after(first.report) == (None, None)  # it made the table
    dry = ok(write(s, "sales.orders", orders(3), dry_run=True))
    assert before_and_after(dry.report) == (2, 5)
    assert before_and_after(ok(write(s, "sales.orders", orders(3))).report) == (2, 5)
    again = ok(s.dispatch("dataset.fetch_all", table="sales.orders", to="sales.orders"))
    assert before_and_after(again.report["written"]) == (5, 10)
    new = ok(write(s, "sales.orders", orders(1), mode="overwrite"))
    assert before_and_after(new.report) == (None, None)
    assert before_and_after(ok(write(s, "sales.orders", orders(0))).report) == (1, 1)


def test_an_append_to_a_table_whose_rows_the_log_does_not_count_says_nothing_of_them(s):
    ok(write(s, "sales.orders", orders()))
    (commit,) = (lake_folder(s) / "orders" / "_delta_log").glob("*.json")
    lines = [json.loads(line) for line in commit.read_text("utf-8").splitlines()]
    for line in lines:
        line.get("add", {}).pop("stats", None)
    commit.write_text("\n".join(map(json.dumps, lines)), "utf-8")
    assert before_and_after(ok(write(s, "sales.orders", orders())).report) == (None, None)
    assert ok(read(s, "sales.orders")).value.num_rows == 4


def test_an_append_that_is_made_does_not_fail_as_its_rows_can_not_be_counted(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))

    def unreadable(table: Any) -> int:
        raise RuntimeError("a log this deltalake does not count")

    monkeypatch.setattr(delta_tables, "_rows_in", unreadable)
    res = ok(write(s, "sales.orders", orders()))
    assert (res.report["version"], before_and_after(res.report)) == (1, (None, None))
    assert ok(read(s, "sales.orders")).value.num_rows == 4


def test_a_dry_run_writes_nothing_and_says_the_version_it_would_make(s):
    out = ok(write(s, "sales.orders", orders(), dry_run=True))
    assert dict(out.report) == {
        "table": "sales.orders",
        "table_id": f"{lake_id(s)}/orders",
        "version": 0,
        "rows": 2,
        "mode": "append",
        "created": True,
        "dry_run": True,
    }
    assert lake_table_artifacts(s) == [] and not (lake_folder(s) / "orders").exists()
    ok(write(s, "sales.orders", orders()))
    again = ok(write(s, "sales.orders", orders(5), dry_run=True))
    assert (again.report["version"], again.report["rows"], again.report["created"]) == (1, 5, False)
    assert ok(s.dispatch("dataset.show", table="sales.orders")).report["version"] == 0
    temps = ok(s.dispatch("storage.list", kind="temp")).report["scopes"]
    assert temps == []  # the probe's scratch went with the call


def test_write_then_read_exact_types(s):
    out = ok(write(s, "sales.orders", orders()))
    assert out.report["table_id"] == f"{lake_id(s)}/orders"
    assert own(out.report) == {
        "table": "sales.orders",
        "version": 0,
        "rows": 2,
        "mode": "append",
        "created": True,
        "dry_run": False,
    }
    back = ok(read(s, "sales.orders"))
    assert back.value.equals(orders())
    assert back.metrics["rows"] == 2 and back.report["version"] == 0
    assert back.classification == "internal"  # the lake's level


def test_zero_row_table_keeps_schema(s):
    assert ok(write(s, "sales.empty", orders(0))).report["rows"] == 0
    back = ok(read(s, "sales.empty")).value
    assert back.num_rows == 0 and back.schema.equals(orders(0).schema)
    assert ok(s.dispatch("dataset.fetch_one", table="sales.empty")).value.num_rows == 0


def test_write_append_overwrite_versions(s):
    ok(write(s, "sales.orders", orders()))
    assert ok(write(s, "sales.orders", orders())).report["version"] == 1
    assert ok(read(s, "sales.orders")).value.num_rows == 4
    out = ok(write(s, "sales.orders", orders(1), mode="overwrite"))
    assert (out.report["version"], out.report["mode"], out.report["created"]) == (
        2,
        "overwrite",
        False,
    )
    assert ok(read(s, "sales.orders")).value.num_rows == 1
    assert ok(read(s, "sales.orders@0")).value.num_rows == 2


def test_fetch_all_table_version(s):
    ok(write(s, "sales.orders", orders(2)))
    ok(write(s, "sales.orders", orders(3)))
    old = ok(read(s, "sales.orders@0"))
    id_ = ok(s.dispatch("dataset.show", table="sales.orders@0")).report["version_id"]
    assert old.value.num_rows == 2
    assert dict(old.report) == {"table": "sales.orders", "version": 0, "version_id": id_}
    assert ok(s.dispatch("dataset.fetch_one", table="sales.orders@1")).value.num_rows == 1
    cur = ok(s.dispatch("dataset.fetch_many", table="sales.orders@1", size=2))
    assert cur.value.num_rows == 2 and cur.report["done"] is False
    closed = s.close_cursor(cur.run_id)  # a cursor is a runtime's: main holds none
    assert closed.status is Status.SUCCESS and closed.classification == "internal"
    assert ok(s.dispatch("dataset.show", table="sales.orders@0")).report["rows"] == 2
    e = error(read(s, "sales.orders@7"))
    assert (e.code, e.category) == ("TABLE_VERSION_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "newest is 1" in e.message and "sales.orders@1" in e.hint
    assert "toft dataset history sales.orders" in e.hint


def test_a_version_that_is_not_there_is_known_while_a_read_is_planned(s):
    """So a call that makes it as one of several (a pipeline's run) has done none of them."""
    ok(write(s, "sales.orders", orders(2)))
    plan_of(s, "dataset.fetch_all", table="sales.orders@0")
    with pytest.raises(HandlerError) as refused:
        plan_of(s, "dataset.fetch_all", table="sales.orders@7")
    assert refused.value.code == "TABLE_VERSION_NOT_FOUND"
    assert "newest is 0" in refused.value.message


def test_a_version_must_fit_a_signed_64_bit_integer(s):
    ok(write(s, "sales.orders", orders()))
    for big in ("9223372036854775808", "99999999999999999999", "9" * 5000):
        e = error(read(s, f"sales.orders@{big}"))
        assert (e.code, e.category) == ("TABLE_VERSION_INVALID", ErrorCategory.INVALID_INPUT)
        assert "9223372036854775807" in e.message and big not in e.message


def test_the_largest_version_is_compared_with_the_newest_before_it_is_loaded(s):
    ok(write(s, "sales.orders", orders()))
    e = error(read(s, "sales.orders@9223372036854775807"))  # deltalake would take ages
    assert e.code == "TABLE_VERSION_NOT_FOUND" and "newest is 0" in e.message


def test_a_version_whose_log_entry_is_gone(s):
    import deltalake

    for n in (1, 2, 3):
        ok(write(s, "sales.orders", orders(n)))
    folder = lake_folder(s) / "orders"
    deltalake.DeltaTable(str(folder)).create_checkpoint()  # the newest no longer needs 0
    (folder / "_delta_log" / "00000000000000000000.json").unlink()
    e = error(read(s, "sales.orders@0"))
    assert (e.code, e.category) == ("TABLE_VERSION_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "log entry is gone" in e.message
    assert ok(read(s, "sales.orders")).value.num_rows == 6


def test_table_version_invalid(s):
    ok(write(s, "sales.orders", orders()))
    for res in (
        read(s, "sales.orders@abc"),
        s.dispatch("dataset.show", table="sales.orders@"),
        write(s, "sales.orders@1", orders()),
        s.dispatch("dataset.history", table="sales.orders@0"),
    ):
        e = error(res)
        assert e.code == "TABLE_VERSION_INVALID", e
    assert "leave out @1" in error(write(s, "sales.orders@1", orders())).hint
    assert ok(read(s, "sales.orders")).value.num_rows == 2  # nothing written


def test_a_write_reports_its_own_version_when_another_writer_commits_right_after(s, monkeypatch):
    import deltalake

    ok(write(s, "sales.orders", orders()))
    folder = str(lake_folder(s) / "orders")
    real = deltalake.write_deltalake

    def and_then_another_writer(*args, **kwargs):
        real(*args, **kwargs)
        real(folder, orders(1), mode="append")  # someone else's commit, version 2

    monkeypatch.setattr(deltalake, "write_deltalake", and_then_another_writer)
    out = ok(write(s, "sales.orders", orders()))
    assert out.report["version"] == 1
    versions = ok(s.dispatch("dataset.history", table="sales.orders")).report["versions"]
    assert {v["version"]: v["run_id"] for v in versions}[1] == out.run_id


def test_overwrite_replaces_columns(s):
    ok(write(s, "sales.orders", orders()))
    new = pa.table({"x": pa.array([1, 2, 3], pa.int32())})
    out = ok(write(s, "sales.orders", new, mode="overwrite"))
    assert out.report["version"] == 1
    assert ok(read(s, "sales.orders")).value.equals(new)
    old = ok(read(s, "sales.orders@0")).value
    assert "amt" in old.column_names and old.num_rows == 2


def test_schema_mismatch_hint(s):
    ok(write(s, "sales.orders", orders()))
    other = pa.table({"id": pa.array([1], pa.int64()), "extra": ["y"]})
    for res in (write(s, "sales.orders", other), write(s, "sales.orders", other, dry_run=True)):
        e = error(res)
        assert (e.code, e.category) == ("SCHEMA_MISMATCH", ErrorCategory.INVALID_INPUT)
        assert "--mode overwrite" in e.hint and "toft dataset show sales.orders" in e.hint
        assert "extra" in e.message and "amt" in e.message  # which columns differ
    assert ok(s.dispatch("dataset.show", table="sales.orders")).report["version"] == 0


def test_history_has_run_id(s):
    first = ok(write(s, "sales.orders", orders()))
    second = ok(write(s, "sales.orders", orders(3), mode="overwrite"))
    out = ok(s.dispatch("dataset.history", table="sales.orders"))
    versions = out.report["versions"]
    assert [v["version"] for v in versions] == [1, 0]
    assert [v["run_id"] for v in versions] == [second.run_id, first.run_id]
    assert [v["rows"] for v in versions] == [3, 2]
    assert {v["operation"] for v in versions} == {"WRITE"}
    assert all(
        set(v) == {"version", "at", "operation", "rows", "run_id", "readable"} for v in versions
    )
    assert dt.datetime.fromisoformat(versions[0]["at"]).tzinfo is not None
    assert [v["version"] for v in ok(s.dispatch(
        "dataset.history", table="sales.orders", limit=1
    )).report["versions"]] == [1]  # fmt: skip
    e = error(s.dispatch("dataset.history", table="sales.orders", limit=0))
    assert e.code == "INVALID_PARAMS"


def test_show_reports_the_table_the_lake_level_and_the_artifact(s):
    ok(write(s, "sales.orders", orders(3)))
    (artifact,) = s.dispatch("artifacts.find", type="lake_table").report["artifacts"]
    ok(s.dispatch("storage.mark", scope="work/sales", classification="confidential"))
    report = dict(ok(s.dispatch("dataset.show", table="sales.orders")).report)
    history = ok(s.dispatch("dataset.history", table="sales.orders")).report["versions"]
    made = {key: history[0][key] for key in ("at", "operation", "run_id")}
    assert report.pop("bytes") > 0 and report.pop("mark") and report.pop("version_id")
    assert report.pop("delta_id")
    assert report == {
        "table": "sales.orders",
        "table_id": f"{lake_id(s)}/orders",
        "lake": "sales",
        "scope": "work/sales",
        "version": 0,
        **made,
        "outside": False,
        "rows": 3,
        "files": 1,
        "columns": [
            {"name": "id", "type": "int64"},
            {"name": "amt", "type": "decimal128(18, 2)"},
            {"name": "ts", "type": "timestamp[us, tz=UTC]"},
            {"name": "note", "type": "string"},
        ],
        "level": "confidential",
        "artifact_id": artifact["id"],
        "note": None,
        "contract": {"count": 0, "rules": []},
    }
    assert ok(read(s, "sales.orders")).classification == "confidential"


def test_a_table_keeps_its_own_id_until_it_is_made_anew(s):
    """What is typed for its note is kept by it: neither its name nor its artifact stays."""

    def of(table: str) -> str:
        return str(ok(s.dispatch("dataset.show", table=table)).report["delta_id"])

    ok(write(s, "sales.orders", orders(3)))
    first = of("sales.orders")
    ok(write(s, "sales.orders", pa.table({"other": ["x"]}), mode="overwrite"))
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    assert of("shop.orders") == first
    ok(s.dispatch("storage.create", scope="work/more", kind="lake", alias="sales"))
    ok(write(s, "sales.orders", orders(3)))  # another lake has the name now
    assert of("sales.orders") != first
    away = ok(s.dispatch("storage.trash", scope="work/sales")).report["trash_id"]
    ok(s.dispatch("storage.restore", trash_id=away))
    assert of("shop.orders") == first
    gone = ok(s.dispatch("dataset.drop", table="shop.orders")).report["trash_id"]
    ok(write(s, "shop.orders", orders(3)))
    assert of("shop.orders") != first
    ok(s.dispatch("dataset.drop", table="shop.orders"))
    ok(s.dispatch("dataset.restore", trash_id=gone))
    assert of("shop.orders") == first


def test_a_public_lake_needs_allow_classification_for_internal_rows(s):
    ok(s.dispatch("storage.mark", scope="work/sales", classification="public"))
    e = error(write(s, "sales.orders", orders()))
    assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
    assert "--allow-classification internal" in e.hint
    assert lake_table_artifacts(s) == [] and not (lake_folder(s) / "orders").exists()
    out = ok(write(s, "sales.orders", orders(), allow_classification="internal"))
    assert out.report["classification_override"] == {
        "value": "internal",
        "scope": "public",
        "allowed": "internal",
    }


def test_unknown_names(s):
    ok(write(s, "sales.orders", orders()))
    e = error(write(s, "sales.t", [1, 2]))  # the top level sends Arrow only
    assert e.code == "VALUE_NOT_ARROW"
    e = error(write(s, "sales.t", None))  # refused before it runs: see below
    assert e.code == "VALUE_REQUIRED" and "value=" in e.hint
    for res in (read(s, "sale.orders"), write(s, "sale.orders", orders())):
        e = error(res)
        assert (e.code, e.category) == ("LAKE_NOT_FOUND", ErrorCategory.NOT_FOUND)
        assert "Did you mean `sales`?" in e.hint
    for op in ("dataset.fetch_all", "dataset.fetch_one", "dataset.show", "dataset.history"):
        e = error(s.dispatch(op, table="sales.order"))
        assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND), op
        assert "Did you mean `sales.orders`?" in e.hint
    assert error(read(s, "sales")).code == "INVALID_NAME"
    assert error(write(s, "sales.Bad", orders())).code == "INVALID_NAME"


def test_a_merge_without_keys_makes_no_table(s):
    e = error(write(s, "sales.orders", orders(), mode="merge"))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "keys" in e.hint and "append" in e.hint
    assert lake_table_artifacts(s) == [] and not (lake_folder(s) / "orders").exists()


def test_keys_need_merge(s):
    for mode in ("append", "overwrite"):
        e = error(write(s, "sales.orders", orders(), mode=mode, keys=("id",)))
        assert (e.code, e.category) == ("KEYS_NEED_MERGE", ErrorCategory.INVALID_INPUT)
        assert "keys" in e.hint
    assert lake_table_artifacts(s) == []


def test_a_dry_run_and_the_write_agree_on_an_int32_column_into_an_int64_table(s):
    ok(write(s, "sales.orders", orders()))
    narrow = orders(3).set_column(0, "id", pa.array([7, 8, 9], pa.int32()))
    dry = ok(write(s, "sales.orders", narrow, dry_run=True)).report
    assert (dry["version"], dry["rows"]) == (1, 3)
    done = ok(write(s, "sales.orders", narrow)).report
    assert (done["version"], done["rows"]) == (1, 3)
    back = ok(read(s, "sales.orders")).value
    assert back.schema.field("id").type == pa.int64()  # the table keeps its type
    assert sorted(back.column("id").to_pylist()) == [0, 1, 7, 8, 9]


def dec(text: str, scale: int) -> pa.Array:
    return pa.array([decimal.Decimal(text)], pa.decimal128(38, scale))


@pytest.mark.parametrize(
    ("table", "given", "named"),
    [
        (pa.array([5], pa.int64()), dec("1.5", 1), "amount (decimal128(38, 1) for int64)"),
        (pa.array(["a"]), dec("1.5", 1), "amount (decimal128(38, 1) for string)"),
        (dec("1.5", 1), dec("1.25", 2), "amount (decimal128(38, 2) for decimal128(38, 1))"),
        (pa.array([5], pa.int32()), pa.array([7], pa.int64()), "amount (int64 for int32)"),
        (pa.array([5], pa.int64()), pa.array([1.5]), "amount (double for int64)"),
        (pa.array([1.5]), pa.array([7], pa.int64()), "amount (int64 for double)"),
        (pa.array([True]), pa.array([2], pa.int64()), "amount (int64 for bool)"),
        (pa.array([5], pa.int64()), pa.array(["7"]), "amount (string for int64)"),
        (
            pa.array([1], pa.timestamp("us")),
            pa.array([1], pa.timestamp("us", tz="UTC")),
            "amount (timestamp[us, tz=UTC] for timestamp[us])",
        ),
        (
            pa.array([1], pa.timestamp("us", tz="UTC")),
            pa.array([1], pa.timestamp("ns")),
            "amount (timestamp[ns] for timestamp[us, tz=UTC])",
        ),
        (
            pa.array([decimal.Decimal("1.5")], pa.decimal128(10, 2)),
            pa.array([7], pa.int64()),
            "amount (int64 for decimal128(10, 2))",
        ),
        (
            pa.array([[1]], pa.list_(pa.int64())),
            pa.array([[1.5]], pa.list_(pa.float64())),
            "amount (list<item: double> for list<element: int64>)",
        ),
        (
            pa.array([[1]], pa.list_(pa.int32())),
            pa.array([[2]], pa.list_(pa.int64())),
            "amount (list<item: int64> for list<element: int32>)",
        ),
    ],
    ids=[
        "decimal-into-int64",
        "decimal-into-string",
        "wider-scale",
        "int64-into-int32",
        "double-into-int64",
        "int64-into-double",
        "int64-into-bool",
        "string-into-int64",
        "tz-into-naive",
        "naive-into-tz",
        "int64-into-few-digits",
        "list-of-doubles-into-ints",
        "list-of-int64-into-int32",
    ],
)
def test_an_append_that_would_change_a_value_is_refused(s, table, given, named):
    """deltalake casts an appended column to the table's type, also when that loses the
    value (1.5 into int64 is 1, a decimal into text is text): an append whose column does not
    fit the table's type without loss is SCHEMA_MISMATCH naming it and both types, the dry
    run's verdict too, and the table keeps its rows."""
    ok(write(s, "sales.t", pa.table({"id": pa.array([1], pa.int64()), "amount": table})))
    rows = pa.table({"id": pa.array([2], pa.int64()), "amount": given})
    for dry_run in (True, False):
        e = error(write(s, "sales.t", rows, dry_run=dry_run))
        assert (e.code, e.category) == ("SCHEMA_MISMATCH", ErrorCategory.INVALID_INPUT)
        assert e.message == f"the data's columns do not match sales.t: types differ: {named}"
    shown = ok(s.dispatch("dataset.show", table="sales.t")).report
    assert (shown["version"], shown["rows"]) == (0, 1)
    assert ok(read(s, "sales.t")).value.column("amount").to_pylist() == table.to_pylist()


@pytest.mark.parametrize(
    ("table", "given", "back"),
    [
        (pa.array([5], pa.int64()), pa.array([7], pa.int32()), [5, 7]),
        (pa.array([5], pa.int64()), pa.array([7], pa.uint32()), [5, 7]),
        (pa.array([5], pa.int16()), pa.array([7], pa.int8()), [5, 7]),
        (dec("1.50", 2), dec("2.5", 1), [decimal.Decimal("1.50"), decimal.Decimal("2.50")]),
        (
            dec("1.5", 1),
            pa.array([decimal.Decimal("2.5")], pa.decimal128(10, 1)),
            [decimal.Decimal("1.5"), decimal.Decimal("2.5")],
        ),
        (pa.array([1.5]), pa.array([2.5], pa.float32()), [1.5, 2.5]),
        (pa.array(["a"]), pa.array(["b"], pa.large_string()), ["a", "b"]),
        (pa.array(["a"]), pa.array(["b"]).dictionary_encode(), ["a", "b"]),
        (pa.array([5], pa.int64()), pa.array([None], pa.null()), [5, None]),
        (
            dec("1.5", 1),
            pa.array([7], pa.int64()),
            [decimal.Decimal("1.5"), decimal.Decimal("7.0")],
        ),
        (
            pa.array([1], pa.timestamp("us", tz="UTC")),
            pa.array([2], pa.timestamp("us", tz="Europe/Paris")),
            [dt.datetime(1970, 1, 1, 0, 0, 0, us, tzinfo=dt.UTC) for us in (1, 2)],
        ),
        (
            pa.array([[1]], pa.list_(pa.int64())),
            pa.array([[2]], pa.large_list(pa.int32())),
            [[1], [2]],
        ),
        (pa.array([5], pa.int8()), pa.array([100], pa.uint8()), [5, 100]),
        (
            dec("1.50", 2),
            pa.array([decimal.Decimal("3.5")], pa.decimal64(10, 1)),
            [decimal.Decimal("1.50"), decimal.Decimal("3.50")],
        ),
    ],
    ids=[
        "int32-into-int64",
        "uint32-into-int64",
        "int8-into-int16",
        "narrower-scale",
        "fewer-digits",
        "float-into-double",
        "large-string",
        "dictionary",
        "nulls",
        "int64-into-decimal",
        "zone-into-utc",
        "large-list",
        "uint8-into-an-older-int8-column",
        "decimal64",
    ],
)
def test_an_append_that_widens_without_loss_is_written(s, table, given, back):
    ok(write(s, "sales.t", pa.table({"id": pa.array([1], pa.int64()), "amount": table})))
    rows = pa.table({"id": pa.array([2], pa.int64()), "amount": given})
    assert ok(write(s, "sales.t", rows, dry_run=True)).report["version"] == 1
    assert ok(write(s, "sales.t", rows)).report["version"] == 1
    got = ok(read(s, "sales.t")).value.sort_by("id")
    assert got.schema.field("amount").type == table.type  # the table keeps its type
    assert got.column("amount").to_pylist() == back


NS = 1_765_022_400_000_000_000  # 2025-12-06 12:00 UTC, in nanoseconds


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (pa.array([NS, NS + 1_000], pa.timestamp("ns")), pa.timestamp("us")),
        (pa.array([NS], pa.timestamp("ns", tz="UTC")), pa.timestamp("us", tz="UTC")),
        (pa.array([NS // 10**6], pa.timestamp("ms")), pa.timestamp("us")),
        (pa.array([NS // 10**9], pa.timestamp("s", tz="Europe/Paris")), pa.timestamp("us", "UTC")),
        (pa.array([200, 255, 7], pa.uint8()), pa.int16()),
        (pa.array([40_000], pa.uint16()), pa.int32()),
        (pa.array([3_000_000_000], pa.uint32()), pa.int64()),
        (pa.array([5, 1], pa.uint64()), pa.int64()),
        (pa.array(["a", "b"], pa.string_view()), pa.string()),
        (pa.array(["a"], pa.large_string()), pa.string()),
        (pa.array([b"a"], pa.binary_view()), pa.binary()),
        (pa.array([b"ab"], pa.binary(2)), pa.binary()),
        (pa.array([dt.date(2026, 1, 1)], pa.date64()), pa.date32()),
        (pa.array([[1, 2], []], pa.large_list(pa.int64())), pa.list_(pa.int64())),
        (pa.array([[1]], pa.list_view(pa.int64())), pa.list_(pa.int64())),
        (pa.array([[1, 2]], pa.list_(pa.int64(), 2)), pa.list_(pa.int64())),
        (pa.array([decimal.Decimal("2.5")], pa.decimal64(10, 1)), pa.decimal128(10, 1)),
        (pa.array([decimal.Decimal("2.5")], pa.decimal256(20, 1)), pa.decimal128(20, 1)),
        (
            pa.array(
                [{"t": NS, "u": 200}], pa.struct([("t", pa.timestamp("ns")), ("u", pa.uint8())])
            ),
            pa.struct([("t", pa.timestamp("us")), ("u", pa.int16())]),
        ),
        (
            pa.array([[("k", 200)]], pa.map_(pa.large_string(), pa.uint8())),
            pa.map_(pa.string(), pa.int16()),
        ),
    ],
    ids=[
        "ns",
        "ns-utc",
        "ms",
        "s-paris",
        "uint8",
        "uint16",
        "uint32",
        "uint64",
        "string-view",
        "large-string",
        "binary-view",
        "fixed-size-binary",
        "date64",
        "large-list",
        "list-view",
        "fixed-size-list",
        "decimal64",
        "decimal256",
        "struct",
        "map",
    ],
)
def test_the_rows_a_first_write_took_append_again_unchanged(s, given, kept):
    """A first write keeps each column as Delta stores it (ns timestamps in us, any zone in
    UTC, uint8 as int16, views, large and fixed types as plain ones), and an append takes
    those same rows again: the values read back are the rows' own, twice."""
    rows = pa.table({"id": pa.array(range(len(given)), pa.int64()), "v": given})
    assert ok(write(s, "sales.t", rows)).report["version"] == 0
    assert ok(write(s, "sales.t", rows, dry_run=True)).report["version"] == 1
    assert ok(write(s, "sales.t", rows)).report["version"] == 1
    back = ok(read(s, "sales.t")).value.sort_by([("id", "ascending")])
    assert back.schema.field("v").type.equals(kept)
    # a safe cast refuses a changed value; pyarrow casts a list view wrong, so not one
    view = pa.types.is_list_view(given.type)
    exact = given.to_pylist() if view else given.cast(kept, safe=True).to_pylist()
    assert back.column("v").to_pylist() == [value for value in exact for _ in (1, 2)]


def unchanged_and_unseen(s, table: str, res, value: str, rows: int | None) -> None:
    """The write failed with nothing written (`rows` None: no table was made), and `value`
    is in no result, no run history and no catalog."""
    if rows is None:
        assert error(s.dispatch("dataset.show", table=table)).code == "TABLE_NOT_FOUND"
    else:
        assert ok(s.dispatch("dataset.show", table=table)).report["rows"] == rows
    assert value not in as_json(res) and value not in repr(res)
    home = Path(os.environ["TOFT_HOME"])
    catalogs = [p for p in home.rglob("*.sqlite*") if p.is_file()]
    assert catalogs and all(value.encode() not in p.read_bytes() for p in catalogs)


VALUE_HINT = (
    "Write it as a wider type (for a file, its `types` option), or replace the table with "
    "--mode overwrite."
)


def test_a_value_too_large_for_its_column_is_refused_and_named_by_its_type(s):
    """Each batch is cast to the table's types with a safe cast, so no value changes on its
    way in: one that does not fit is VALUE_DOES_NOT_FIT, from the dry run and the write,
    naming the column and both types, never the value."""
    huge = 2**63 + 5
    rows = pa.table({"v": pa.array([1, huge], pa.uint64())})
    for dry_run in (True, False):
        res = write(s, "sales.u", rows, dry_run=dry_run)
        e = error(res)
        assert (e.code, e.category) == ("VALUE_DOES_NOT_FIT", ErrorCategory.INVALID_INPUT)
        assert e.message == (
            "a value in v (uint64) doesn't fit sales.u's int64 column; nothing was written"
        )
        assert e.hint == VALUE_HINT
        unchanged_and_unseen(s, "sales.u", res, str(huge), None)

    most = 2**63 - 1
    ok(write(s, "sales.d", pa.table({"v": pa.array([decimal.Decimal(1)], pa.decimal128(38, 20))})))
    for dry_run in (True, False):
        res = write(s, "sales.d", pa.table({"v": pa.array([most])}), dry_run=dry_run)
        assert error(res).message == (
            "a value in v (int64) doesn't fit sales.d's decimal128(38, 20) column; "
            "nothing was written"
        )
        unchanged_and_unseen(s, "sales.d", res, str(most), 1)
    ok(write(s, "sales.d", pa.table({"v": pa.array([5])})))  # through decimal128(38, 0)
    back = ok(read(s, "sales.d")).value.column("v").to_pylist()
    assert sorted(back) == [decimal.Decimal(1), decimal.Decimal("5." + "0" * 20)]

    wide = "123456789012345678901234567890123456"  # 36 whole digits: the column holds 34
    ok(write(s, "sales.w", pa.table({"v": pa.array([decimal.Decimal(1)], pa.decimal128(38, 4))})))
    given = pa.table({"v": pa.array([decimal.Decimal(f"{wide}.5")], pa.decimal256(38, 2))})
    res = write(s, "sales.w", given)
    assert error(res).message == (
        "a value in v (decimal256(38, 2)) doesn't fit sales.w's decimal128(38, 4) column; "
        "nothing was written"
    )
    unchanged_and_unseen(s, "sales.w", res, wide, 1)


def test_an_older_table_s_signed_column_takes_unsigned_values_that_fit(s):
    """Before Delta's types were chosen here, deltalake made an int8 column of uint8 rows.
    Such a column takes uint8 values up to 127, and refuses a larger one."""
    import deltalake

    folder = lake_folder(s) / "old"
    deltalake.write_deltalake(str(folder), pa.table({"v": pa.array([7], pa.uint8())}))
    made = pa.schema(deltalake.DeltaTable(str(folder)).schema().to_arrow())
    assert made.field("v").type == pa.int8()
    ok(write(s, "sales.old", pa.table({"v": pa.array([100], pa.uint8())})))
    res = write(s, "sales.old", pa.table({"v": pa.array([200], pa.uint8())}))
    assert error(res).message == (
        "a value in v (uint8) doesn't fit sales.old's int8 column; nothing was written"
    )
    assert sorted(ok(read(s, "sales.old")).value.column("v").to_pylist()) == [7, 100]


def test_a_null_in_a_required_column_is_refused_by_the_dry_run_and_the_write(s):
    required = pa.schema([pa.field("id", pa.int64(), nullable=False), ("note", pa.string())])
    ok(write(s, "sales.t", pa.table({"id": [1], "note": ["a"]}, schema=required)))
    rows = pa.table({"id": pa.array([2, None, None]), "note": ["b", "c", "d"]})
    for dry_run in (True, False):
        e = error(write(s, "sales.t", rows, dry_run=dry_run))
        assert (e.code, e.category) == ("NULL_IN_REQUIRED_COLUMN", ErrorCategory.INVALID_INPUT)
        assert (
            e.message
            == "sales.t's id column is required, and 2 rows have none; nothing was written"
        )
        assert e.hint == (
            "Fill or drop the rows with no id, or replace the table with --mode overwrite."
        )
    assert ok(s.dispatch("dataset.show", table="sales.t")).report["rows"] == 1
    ok(write(s, "sales.t", rows.filter(pa.compute.is_valid(rows.column("id")))))


def test_a_null_in_a_struct_s_required_field_is_refused_by_the_dry_run_and_the_write(s):
    """A struct field the table requires is named by its path: an x of None under a t that
    is there is missing; under a t or an s that is not (a null struct), it is not."""
    inner = pa.struct([pa.field("x", pa.int64(), nullable=False), ("y", pa.string())])
    schema = pa.schema([("id", pa.int64()), ("s", pa.struct([("t", inner)]))])
    first = pa.table({"id": [0], "s": [{"t": {"x": 1, "y": "a"}}]}, schema=schema)
    ok(write(s, "sales.t", first))

    def given(x: list[int | None]) -> pa.Table:
        t = pa.StructArray.from_arrays(
            [pa.array(x, pa.int64()), pa.array(["b", "c", "d", "e", "f"])],
            names=["x", "y"],
            mask=pa.array([False, False, True, False, False]),  # row 2: no t, its x 7 unseen
        )
        mask = pa.array([False, False, False, False, True])  # row 4: no s at all
        return pa.table({"id": range(1, 6), "s": pa.StructArray.from_arrays([t], ["t"], mask=mask)})

    for dry_run in (True, False):
        e = error(write(s, "sales.t", given([2, None, 7, None, None]), dry_run=dry_run))
        assert (e.code, e.category) == ("NULL_IN_REQUIRED_COLUMN", ErrorCategory.INVALID_INPUT)
        assert e.message == (
            "sales.t's s.t.x field is required, and 2 rows have none; nothing was written"
        )
        assert e.hint == (
            "Fill or drop the rows with no s.t.x, or replace the table with --mode overwrite."
        )
    assert ok(s.dispatch("dataset.show", table="sales.t")).report["rows"] == 1
    ok(write(s, "sales.t", given([2, 3, 7, 5, None])))
    back = ok(read(s, "sales.t")).value.sort_by("id").column("s").to_pylist()
    assert [row and row["t"] and row["t"]["x"] for row in back] == [1, 2, 3, None, 5, None]


REQUIRED_X = pa.struct([pa.field("x", pa.int64(), nullable=False), ("y", pa.int64())])


@pytest.mark.parametrize(
    ("rows", "path", "kind"),
    [
        (
            pa.table({"s": pa.array([{"x": 1, "y": 1}, {"x": None, "y": 2}], REQUIRED_X)}),
            "s.x",
            "field",
        ),
        (
            pa.table({"id": [1, None]}, schema=pa.schema([pa.field("id", pa.int64(), False)])),
            "id",
            "column",
        ),
    ],
    ids=["struct-field", "column"],
)
def test_rows_missing_what_their_own_schema_requires_are_refused(s, rows, path, kind):
    """A first write or an overwrite takes its columns from the rows, so a null where the
    rows' own schema requires a value is refused, as an append's is. deltalake would keep
    such a struct as a null struct, its other fields lost, or fail without a name."""
    ok(write(s, "sales.kept", pa.table({"v": ["a"]})))
    for table, mode in (("sales.new", "append"), ("sales.kept", "overwrite")):
        for dry_run in (True, False):
            e = error(write(s, table, rows, mode=mode, dry_run=dry_run))
            assert (e.code, e.category) == ("NULL_IN_REQUIRED_COLUMN", ErrorCategory.INVALID_INPUT)
            assert e.message == (
                f"the rows' own schema requires their {path} {kind}, and 1 row has none; "
                f"nothing was written to {table}"
            )
            assert e.hint == (
                f"Fill or drop the rows with no {path}, or make {path} nullable in the "
                "schema of the rows you write."
            )
    assert not (lake_folder(s) / "new").exists()
    shown = ok(s.dispatch("dataset.show", table="sales.kept")).report
    assert (shown["version"], shown["rows"]) == (0, 1)


def test_a_timestamp_s_nanoseconds_are_cut_with_a_warning(s):
    """Delta keeps microseconds: a timestamp's sub-microsecond part is the one change the
    write makes, on a first write and on an append, with TIMESTAMP_TRUNCATED naming each
    column and how many values lost it (the dry run's report says so too)."""
    at = pa.array([NS + 1_001, NS + 2_000, None, NS + 3_999], pa.timestamp("ns"))
    rows = pa.table({"id": pa.array([1, 2, 3, 4]), "at": at, "end": at})
    for version in (0, 1):
        for dry_run in (True, False):
            res = ok(write(s, "sales.t", rows, dry_run=dry_run))
            assert res.report["version"] == version
            (w,) = res.warnings
            assert (w.code, w.message) == (
                "TIMESTAMP_TRUNCATED",
                "sales.t keeps timestamps to the microsecond, so the sub-microsecond part was "
                "cut from 2 values of at, 2 values of end",
            )
    back = ok(read(s, "sales.t")).value.sort_by("id").column("at").cast(pa.int64())
    micros = [NS // 1000 + 1, NS // 1000 + 2, None, NS // 1000 + 3]
    assert back.to_pylist() == [m for m in micros for _ in (1, 2)]


NOT_IN_DELTA_HINT = (
    "Cast them first: for a CSV, Excel, JSON or XML file, its `types` option (e.g. a time of "
    "day as `string`); for a Parquet file or a table you pass, cast the columns before you "
    "write them; or leave them out."
)
NOT_IN_DELTA = {
    "float16": pa.array([None, None], pa.float16()),
    "decimal256(76,2)": pa.array([decimal.Decimal("1.50"), None], pa.decimal256(76, 2)),
    "time64": pa.array([1, None], pa.time64("us")),
    "duration": pa.array([1, None], pa.duration("s")),
    "interval": pa.array([(1, 2, 3), None], pa.month_day_nano_interval()),
    "list<time32>": pa.array([[1], None], pa.list_(pa.time32("s"))),
    "struct<float16>": pa.array([{"x": None}, None], pa.struct([("x", pa.float16())])),
}


@pytest.mark.parametrize("values", NOT_IN_DELTA.values(), ids=NOT_IN_DELTA.keys())
def test_a_type_a_lake_table_cannot_hold_is_refused_by_the_dry_run_and_the_write(s, values):
    """Delta has no type for these: refused by their type before deltalake sees a row, the
    same by the dry run and the write, a first write, an append or an overwrite (before an
    append's columns are compared: decimal256(76, 2) is this, not SCHEMA_MISMATCH)."""
    ok(write(s, "sales.kept", pa.table({"id": [0], "v": ["a"]})))
    rows = pa.table({"id": [1, 2], "v": values})
    for table, mode in (
        ("sales.new", "append"),
        ("sales.kept", "append"),
        ("sales.kept", "overwrite"),
    ):
        for dry_run in (True, False):
            e = error(write(s, table, rows, mode=mode, dry_run=dry_run))
            assert (e.code, e.category) == ("TYPE_NOT_IN_DELTA", ErrorCategory.UNSUPPORTED)
            assert e.message == f"v is {values.type}, which a lake table can't hold"
            assert e.hint == NOT_IN_DELTA_HINT
    assert not (lake_folder(s) / "new").exists()
    assert ok(s.dispatch("dataset.show", table="sales.kept")).report["rows"] == 1


def test_every_column_a_lake_table_cannot_hold_is_named_in_one_refusal(s):
    """An Excel sheet's time and duration columns are refused together, in their order,
    the dry run as the write: one retry can cast them all."""
    rows = pa.table(
        {
            "id": [1],
            "t": pa.array([1], pa.time64("us")),
            "d": pa.array([1], pa.duration("us")),
            "f": pa.array([None], pa.float16()),
        }
    )
    for dry_run in (True, False):
        e = error(write(s, "sales.e", rows, dry_run=dry_run))
        assert (e.code, e.hint) == ("TYPE_NOT_IN_DELTA", NOT_IN_DELTA_HINT)
        assert e.message == (
            "t is time64[us], d is duration[us] and f is halffloat, which a lake table can't hold"
        )
    two = rows.drop_columns(["f"])
    assert error(write(s, "sales.e", two)).message == (
        "t is time64[us] and d is duration[us], which a lake table can't hold"
    )


def test_a_cast_pyarrow_has_no_kernel_for_is_refused_by_its_type():
    """No type found reaches it (each is refused first, or cast), so a stand-in array whose
    cast has no kernel: the column is named by its type, never pyarrow's text."""
    from toft_dataset.types.delta.columns import Fit

    @dataclass
    class NoKernel:
        type: pa.DataType = field(default_factory=pa.int64)

        def cast(self, to, safe=True):
            raise pa.ArrowNotImplementedError(f"no kernel for {SENTINEL}")

    fit = Fit("sales.t", pa.schema([("v", pa.int64())]), pa.schema([("v", pa.string())]))
    with pytest.raises(HandlerError) as raised:
        fit.column("v", NoKernel(), pa.string())
    e = raised.value
    assert (e.code, e.category) == ("TYPE_NOT_IN_DELTA", ErrorCategory.UNSUPPORTED)
    assert (e.message, e.hint) == ("v is int64, which a lake table can't hold", NOT_IN_DELTA_HINT)
    assert SENTINEL not in str(e) and e.__cause__ is None and e.__suppress_context__


def test_a_dictionary_of_string_views_is_written_twice_exactly(s):
    """A dictionary's values are cast before it is decoded: Delta keeps it as its values'
    type, nulls (in the indices and in the dictionary) and a slice's offset kept."""
    words = pa.array(["a", None, "ccc", "a", "dd"], pa.string_view())
    indices = pa.array([0, 1, None, 2, 0, 4, 3], pa.int8())
    column = pa.DictionaryArray.from_arrays(indices, words).slice(1)
    rows = pa.table({"id": pa.array(range(6)), "v": column})
    want = [None, None, "ccc", "a", "dd", "a"]
    ok(write(s, "sales.words", rows))
    ok(write(s, "sales.words", rows))
    back = ok(read(s, "sales.words")).value.sort_by("id")
    assert back.schema.field("v").type == pa.string()
    assert back.column("v").to_pylist() == [v for v in want for _ in (1, 2)]


def _pair(first: str, second: str) -> pa.Array:
    """A struct column of two uint8 fields: the cast into the table's int16 reads each."""
    fields = [pa.field(first, pa.uint8()), pa.field(second, pa.uint8())]
    return pa.StructArray.from_arrays([pa.array([1], pa.uint8())] * 2, fields=fields)


@pytest.mark.parametrize(
    ("names", "repeated"),
    [
        (["id", "note", "id"], "id twice"),
        (["id", "Note", "note", "NOTE"], "Note, note and NOTE"),
        (["id", "id", "Id", "note", "note"], "id, id and Id; note twice"),
        (["id", "s"], "s.a and s.A"),
        (["id", "l"], "l.x twice"),
        (["id", "m"], "m.a and m.A"),
        (["id", "k"], "k.a and k.A"),
    ],
    ids=["exact", "case-only", "both", "in-a-struct", "in-a-list", "in-a-map", "in-a-map-key"],
)
@pytest.mark.parametrize("table", ["sales.new", "sales.kept"], ids=["first-write", "append"])
@pytest.mark.parametrize("dry_run", [True, False], ids=["dry-run", "write"])
def test_repeated_column_names_are_refused(s, names, repeated, table, dry_run):
    """Delta takes `a` and `A` as one column, in a struct too: names repeated, exactly or in
    another case, are refused before Delta sees the rows, named by their path, and nothing
    is written."""
    ok(write(s, "sales.kept", pa.table({"id": [0], "note": ["a"]})))
    nested = {
        "s": _pair("a", "A"),
        "l": pa.ListArray.from_arrays(pa.array([0, 1], pa.int32()), _pair("x", "x")),
        "m": pa.MapArray.from_arrays(pa.array([0, 1], pa.int32()), ["k"], _pair("a", "A")),
        "k": pa.MapArray.from_arrays(pa.array([0, 1], pa.int32()), _pair("a", "A"), ["v"]),
    }
    columns = [
        nested.get(n, pa.array([1]) if n.casefold() == "id" else pa.array(["b"])) for n in names
    ]
    rows = pa.Table.from_arrays(columns, names=names)
    e = error(write(s, table, rows, dry_run=dry_run))
    assert (e.code, e.category) == ("DUPLICATE_COLUMNS", ErrorCategory.INVALID_INPUT)
    assert e.message == (
        f"the rows passed repeat column names, which Delta does not tell apart by case: "
        f"{repeated}; {table} was not written"
    )
    assert e.hint == "Rename or drop one of each pair, then write again."
    assert not (lake_folder(s) / "new").exists()
    assert ok(s.dispatch("dataset.show", table="sales.kept")).report["rows"] == 1


def test_a_refused_first_write_leaves_no_folder_and_a_refused_append_removes_nothing(s):
    """deltalake makes a table's folder before it reads a row: a first write refused while
    it reads (VALUE_DOES_NOT_FIT) removes the folder it made, so the doctor finds nothing
    stray. A folder that was there before, and a table refused an append, keep all."""
    lake = lake_folder(s)
    too_big = pa.table({"v": pa.array([2**63 + 5], pa.uint64())})
    assert error(write(s, "sales.u64", too_big)).code == "VALUE_DOES_NOT_FIT"
    assert not (lake / "u64").exists()

    (lake / "kept").mkdir()  # made by hand: not this write's to remove
    assert error(write(s, "sales.kept", too_big)).code == "VALUE_DOES_NOT_FIT"
    assert (lake / "kept").is_dir()

    ok(write(s, "sales.t", pa.table({"v": pa.array([1], pa.int64())})))
    before = sorted(p.relative_to(lake) for p in (lake / "t").rglob("*"))
    assert error(write(s, "sales.t", too_big)).code == "VALUE_DOES_NOT_FIT"
    assert sorted(p.relative_to(lake) for p in (lake / "t").rglob("*")) == before


def test_no_row_values_in_history(s, tmp_path):
    results = [
        ok(write(s, "sales.orders", orders(note=SENTINEL))),
        ok(read(s, "sales.orders")),
        ok(s.dispatch("dataset.show", table="sales.orders")),
        ok(s.dispatch("dataset.history", table="sales.orders")),
        ok(write(s, "sales.orders", orders(note=SENTINEL), dry_run=True)),
    ]
    # text for an int64 column: refused by its type, before deltalake sees the value
    refused = write(s, "sales.orders", orders(1).set_column(0, "id", pa.array([SENTINEL])))
    assert error(refused).code == "SCHEMA_MISMATCH"
    # a value too large for its column, of a type that fits it: pyarrow's message holds it
    big = "3141592653589793238462643383279502884"
    ok(write(s, "sales.amounts", pa.table({"amount": dec("1.50", 2)})))
    failed = write(s, "sales.amounts", pa.table({"amount": dec(f"{big}.1", 1)}))
    assert error(failed).code == "VALUE_DOES_NOT_FIT"
    for res in (*results, refused, failed):
        for value in (SENTINEL, big):
            assert value not in as_json(res) and value not in repr(res)
    home = Path(os.environ["TOFT_HOME"])
    catalogs = [p for p in home.rglob("*.sqlite*") if p.is_file()]
    assert catalogs  # so the check below reads something
    for value in (SENTINEL, big):
        assert all(value.encode() not in p.read_bytes() for p in catalogs)


@pytest.mark.parametrize(
    ("raised", "code"),
    [
        (TypeError, "UNEXPECTED_ERROR"),  # a bug, not the table: the Dispatcher names its type
        (KeyError, "UNEXPECTED_ERROR"),
        (pa.ArrowInvalid, "TABLE_NOT_WRITTEN"),
        (Exception, "TABLE_NOT_WRITTEN"),  # deltalake 1.7's own, for a value that does not cast
    ],
)
def test_only_what_the_writer_raises_is_table_not_written(s, monkeypatch, raised, code):
    import deltalake

    def broken(*args, **kwargs):
        raise raised(f"failed at {SENTINEL}")

    monkeypatch.setattr(deltalake, "write_deltalake", broken)
    res = write(s, "sales.orders", orders())
    assert error(res).code == code
    assert SENTINEL not in as_json(res)


def test_a_delta_error_from_the_writer_is_table_not_written(s, monkeypatch):
    import deltalake

    def broken(*args, **kwargs):
        raise deltalake.exceptions.DeltaError(f"failed at {SENTINEL}")

    monkeypatch.setattr(deltalake, "write_deltalake", broken)
    res = write(s, "sales.orders", orders())
    assert error(res).code == "TABLE_NOT_WRITTEN" and SENTINEL not in as_json(res)


def test_a_damaged_delta_log_is_named_by_type_only(s):
    ok(write(s, "sales.orders", orders()))
    log = lake_folder(s) / "orders" / "_delta_log" / "00000000000000000000.json"
    log.write_bytes(f"not json {SENTINEL}".encode())
    for res in (
        s.dispatch("dataset.show", table="sales.orders"),
        read(s, "sales.orders"),
        read(s, "sales.orders@0"),  # damaged, not a missing version
        s.dispatch("dataset.history", table="sales.orders"),
    ):
        e = error(res)
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert SENTINEL not in as_json(res)


def test_without_deltalake_the_call_says_how_to_install_it(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    monkeypatch.setitem(sys.modules, "deltalake", None)  # importing it raises ImportError
    for res in (write(s, "sales.orders", orders()), read(s, "sales.orders")):
        e = error(res)
        assert (e.code, e.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)
        assert "uv sync --all-packages --extra all" in e.hint
        assert "toft runtimes install RUNTIME dataset" in e.hint


def test_without_deltalake_a_call_on_a_thread_says_it_too(s, monkeypatch):
    """There the first import is on a thread of its own on Windows: its error comes back."""
    ok(write(s, "sales.orders", orders()))

    class NoDeltalake:
        def find_spec(self, name, path=None, target=None):
            if name == "deltalake":
                raise ModuleNotFoundError(f"No module named {name!r}", name=name)

    monkeypatch.delitem(sys.modules, "deltalake")
    monkeypatch.setattr(sys, "meta_path", [NoDeltalake(), *sys.meta_path])
    with ThreadPoolExecutor(1) as pool:
        e = error(pool.submit(read, s, "sales.orders").result())
    assert (e.code, e.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)


def test_a_refused_first_write_whose_folder_stays_says_so_in_its_hint(s, monkeypatch):
    """The empty folder a refused first write made, when the OS keeps it: the write's own
    error still comes back, and its hint names the folder left and how to remove it. (The
    first 16 MiB of rows are looked at before there is a folder; the bad value is after them.)"""
    schema = pa.schema({"v": pa.uint64(), "note": pa.string()})
    good = pa.record_batch([[1] * 5000, ["x" * 4000] * 5000], schema)
    bad = pa.record_batch([[2**63 + 5], ["x"]], schema)
    too_big = pa.RecordBatchReader.from_batches(schema, iter([good, bad]))

    def refused(self):
        raise PermissionError(13, "the OS's own words")

    monkeypatch.setattr(ScopedPath, "rmdir", refused)
    e = error(write(s, "sales.u64", too_big))
    assert e.code == "VALUE_DOES_NOT_FIT"
    assert (lake_folder(s) / "u64").is_dir() and "PermissionError" in e.hint
    assert "remove the folder u64 in the lake's folder" in e.hint
    assert "toft storage show work/sales gives its path" in e.hint
    assert "the OS's own words" not in e.message + e.hint


def test_a_dry_run_whose_scratch_stays_warns_with_storage_s_fix(s, monkeypatch):
    """A dry run's scratch scope that storage cannot remove yet (a file still open): the
    dry run's result carries storage's TEMP_NOT_REMOVED, never a silent leftover."""
    ok(write(s, "sales.orders", orders()))

    def busy(self, *args, **kwargs):
        exc = PermissionError(13, "the OS's own words")
        exc.winerror = 32
        raise exc

    monkeypatch.setattr(ScopedPath, "unlink", busy)
    res = ok(write(s, "sales.orders", orders(), dry_run=True))
    assert res.report["dry_run"] is True
    assert [w.code for w in res.warnings] == ["TEMP_NOT_REMOVED"]


def test_a_write_of_rows_with_no_columns_is_refused_before_delta_sees_it(s):
    """No table can hold rows with no columns: NO_COLUMNS, not Delta's TABLE_NOT_WRITTEN,
    and nothing is written, into a new table or an existing one."""
    nothing = pa.table({})
    e = error(write(s, "sales.orders", nothing))
    assert (e.code, e.category) == ("NO_COLUMNS", ErrorCategory.INVALID_INPUT)
    assert e.hint == "Pass a table with at least one column."
    assert not (lake_folder(s) / "orders").exists() and lake_table_artifacts(s) == []
    ok(write(s, "sales.orders", orders()))
    for mode in ("append", "overwrite"):
        assert error(write(s, "sales.orders", nothing, mode=mode)).code == "NO_COLUMNS"
    shown = ok(s.dispatch("dataset.show", table="sales.orders")).report
    assert (shown["version"], shown["rows"]) == (0, 2)


def test_write_keys_take_a_list_from_python(s):
    ok(write(s, "sales.orders", orders(), mode="merge", keys=["id"]))


FIRST_ROW = """
import toft
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig

toft.init(vault=VaultConfig(secret_store=MemorySecrets()))
for _ in range(3):
    print(toft.dataset.fetch_one(table="sales.big").num_rows, flush=True)
"""


def test_a_script_that_ends_as_arrow_still_reads_a_table_ends_well(main, tmp_path):
    """The first row is in a small file, and the scan after it reads a big one by then. Reads
    that went through Python crashed the process on Linux, and it never ended on macOS."""
    column = pa.nulls(4_000_000, pa.int64()).fill_null(0)
    big = pa.table({name: column for name in "abcd"})  # 128 MB: two files, a row group each
    plain = deltalake.WriterProperties(
        compression="UNCOMPRESSED",
        max_row_group_size=big.num_rows,
        default_column_properties=deltalake.ColumnProperties(dictionary_enabled=False),
    )
    for rows in (big, big.slice(0, 1)):  # the newest file is read first
        deltalake.write_deltalake(
            str(lake_folder(main) / "big"), rows, mode="append", writer_properties=plain
        )
    main.close()
    done = subprocess.run(
        [sys.executable, "-c", FIRST_ROW],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tmp_path,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "1\n" * 3, "")


ON_THREADS_THAT_END = """
import threading

import toft
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig


def read():
    print(toft.dataset.fetch_all(table="sales.orders").num_rows, flush=True)


def use():
    import deltalake

    deltalake.schema.PrimitiveType("string")


toft.init(vault=VaultConfig(secret_store=MemorySecrets()))
for work in [read, *[use] * 1000, read]:
    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
"""


def test_lake_tables_are_read_on_threads_that_end(main, tmp_path):
    """On Windows deltalake crashed the process some 250 threads after the one that had imported
    it was gone."""
    ok(write(main, "sales.orders", orders()))
    main.close()
    done = subprocess.run(
        [sys.executable, "-c", ON_THREADS_THAT_END],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "2\n" * 2, "")
