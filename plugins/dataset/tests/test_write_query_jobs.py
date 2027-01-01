"""`dataset.write_query` as a step of a job: its plan has all that the job may do, and the rows go
straight from the query to the table, in the job's own runtime."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

import toft_dataset
import toft_query
from toft.core.errors import ErrorCategory
from toft.core.params import Params
from toft.dispatch import FetchConfig, Handler, ModuleSpec, Outcome, Planner, Request
from toft.testing import inline_session, plan_of

from .conftest import (
    UNIQUE,
    contract,
    error,
    lake_folder,
    lake_table_artifacts,
    ok,
    read,
    shown,
    with_ids,
    write,
)

MORE = "SELECT * REPLACE (id + 10 AS id) FROM sales.orders"


@dataclass(frozen=True, kw_only=True)
class StepParams(Params):
    """What a step passes on."""

    given: dict[str, Any] = field(metadata={"help": "The params of its dataset.write_query."})


BEFORE: list[Callable[[], Any]] = []


class Step(Handler):
    """One dataset.write_query in a runtime."""

    name = "stepper.step"
    module = "stepper"
    params_cls = StepParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: StepParams, planner: Planner) -> None:
        planner.child("dataset.write_query", **params.given)

    def on_handle(self, request: Request[StepParams]) -> Outcome:
        for act in BEFORE:  # a test's change between the plan and the write
            act()
        done = self.context.dispatch("dataset.write_query", **request.params.given)
        planned = request.planned is not None
        return Outcome(
            report={**done.report, "planned": planned}, classification=done.classification
        )


STEPPER = ModuleSpec("stepper", FetchConfig, (Step,))


@pytest.fixture
def j() -> Iterator[Any]:
    modules = (toft_dataset.MODULE, toft_query.MODULE, STEPPER)
    with inline_session(modules=modules) as session:
        for lake, level in (("sales", "internal"), ("secret", "restricted")):
            scope = f"work/{lake}"
            ok(session.dispatch("storage.create", scope=scope, kind="lake", classification=level))
        ok(write(session, "sales.orders", with_ids(1, 2)))
        ok(write(session, "secret.own", with_ids(7)))
        yield session


def step(j: Any, table: str = "sales.orders", mode: str = "append", **params: Any) -> Any:
    return j.dispatch("stepper.step", given=given(table, mode, **params))


def given(table: str, mode: str, **params: Any) -> dict[str, Any]:
    source = {} if "saved_query" in params else {"sql": MORE}
    return {"table": table, "mode": mode, **source, **params}


def ids(j: Any, table: str = "sales.orders") -> list[int]:
    return sorted(ok(read(j, table)).value["id"].to_pylist())


def test_a_job_writes_what_main_would(j):
    done = ok(step(j))
    assert ids(j) == [1, 2, 11, 12] and done.report["planned"] is True
    assert (done.report["rows"], done.report["version"]) == (2, 1)
    assert done.report["versions"] == {"sales.orders": 0}
    made = ok(step(j, "sales.fresh", "new"))
    assert made.report["created"] and ids(j, "sales.fresh") == [11, 12, 21, 22]
    assert "sales.fresh" in lake_table_artifacts(j)  # main registered it after the job


def test_a_job_s_plan_has_the_one_write_that_it_makes(j):
    plan = plan_of(j, "stepper.step", given=given("sales.orders", "replace"))
    (query, wrote) = plan.children
    assert [query.operation, wrote.operation] == ["dataset.write_query", "dataset.write"]
    assert dict(wrote.params) | {
        "table": "sales.orders",
        "mode": "overwrite",
        "classification": "internal",
        "onto": "version",
        "onto_id": shown(j)["version_id"],
    } == dict(wrote.params)
    plan = plan_of(j, "stepper.step", given=given("sales.orders", "replace", dry_run=True))
    assert [child.operation for child in plan.children] == ["dataset.write_query"]
    assert plan.deferred == ()


def test_the_run_of_a_job_keeps_what_was_read(j):
    done = ok(step(j))
    runs = ok(j.dispatch("runs.show", run_id=done.run_id)).report["children"]
    (wrote,) = [run["run_id"] for run in runs if run["operation"] == "dataset.write_query"]
    report = ok(j.dispatch("runs.show", run_id=wrote)).report["result"]["report"]
    assert report["versions"] == {"sales.orders": 0}
    assert report["version_ids"] == {"sales.orders": shown(j, "sales.orders@0")["version_id"]}


def test_a_job_s_dry_run_changes_nothing(j):
    done = ok(step(j, mode="replace", dry_run=True))
    assert done.report["would"].startswith("put the query's rows and its 4 columns")
    assert shown(j)["version"] == 0


def test_a_job_writes_a_saved_query(j):
    ok(j.dispatch("query.save", name="more", sql=MORE, engine="lakes"))
    done = ok(step(j, "sales.fresh", "new", saved_query="more"))
    assert (done.report["query"], ids(j, "sales.fresh")) == ("more", [11, 12])


def test_what_main_can_refuse_starts_no_job(j, monkeypatch):
    monkeypatch.setitem(globals(), "BEFORE", [lambda: pytest.fail("the job began")])
    for code, call in {
        "TABLE_EXISTS": {"mode": "new"},
        "TABLE_NOT_FOUND": {"table": "sales.ordres"},
        "READ_ONLY_SQL": {"sql": "DROP TABLE sales.orders"},
        "CLASSIFICATION_BLOCKED": {"sql": "SELECT * FROM secret.own"},
        "NO_SUCH_TABLE": {"sql": "SELECT * FROM secrets.own"},
    }.items():
        assert error(step(j, **call)).code == code


@pytest.mark.parametrize("ruled", [False, True])
def test_a_table_changed_after_the_plan_is_not_replaced(j, monkeypatch, ruled):
    """The job was planned for the version that it was at."""
    if ruled:
        ok(contract(j, "sales.orders", rules=UNIQUE))
    act = [lambda: ok(write(j, "sales.orders", with_ids(99)))]
    monkeypatch.setitem(globals(), "BEFORE", act)
    for mode in ("replace", "append"):  # the append's rows are made of the table's own
        e = error(step(j, mode=mode))
        assert (e.code, e.category) == ("TABLE_CHANGED", ErrorCategory.CONFLICT)
        act[:] = [lambda: ok(write(j, "sales.orders", with_ids(98)))]
    assert ids(j) == [1, 2, 98, 99]


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_contract_set_after_the_plan_is_told(j, monkeypatch, dry_run):
    act = [lambda: ok(contract(j, "sales.orders", rules=UNIQUE))]
    monkeypatch.setitem(globals(), "BEFORE", act)
    assert error(step(j, mode="replace", dry_run=dry_run)).code == "CONTRACT_CHANGED"
    assert shown(j)["version"] == 0


def test_a_table_made_after_the_plan_is_not_added_to(j, monkeypatch):
    monkeypatch.setitem(globals(), "BEFORE", [lambda: ok(write(j, "sales.fresh", with_ids(99)))])
    assert error(step(j, "sales.fresh", "new")).code == "TABLE_CHANGED"
    assert ids(j, "sales.fresh") == [99] and (lake_folder(j) / "fresh").is_dir()
