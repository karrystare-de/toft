"""A saved query reaches a job only through its ticket: a runtime operation that plans
`ask query.text(name, rev=)`, as a pipeline's source does, gets the SQL of that revision in its
ticket, whatever is saved after. `reader` is a test module with one such operation."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import ClassVar

import pytest

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Planner, Request
from toft.session import Session
from toft.testing import inline_session, plan_of

from .conftest import MODULES, ORDERS, ok, refused, save


@dataclass(frozen=True, kw_only=True)
class ReadParams(Params):
    name: str
    rev: int | None = None
    operation: str = "query.text"

    @property
    def asked(self) -> dict[str, object]:
        which = {"a": 1, "b": 1} if self.operation == "query.diff" else {"rev": self.rev}
        return {"name": self.name, **which}


class Read(Handler):
    """Read a saved query's text in a job."""

    name = "reader.read"
    module = "reader"
    params_cls = ReadParams
    safety_tier = "S0"
    runs_in = "runtime"
    after_plan: ClassVar[list] = []  # what a test runs once main has planned the call

    @classmethod
    def plan(cls, params: ReadParams, planner: Planner) -> None:
        planner.ask(params.operation, **params.asked)
        for step in cls.after_plan:
            step()

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        got = self.context.dispatch(p.operation, **p.asked)
        return Outcome(report={"sql": got.report["sql"], "rev": got.report["rev"]})


READER = ModuleSpec("reader", ModuleConfig, (Read,))


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(*MODULES, READER)) as session:
        yield session
    Read.after_plan.clear()


def test_the_plan_carries_the_revision_s_sql_and_only_needs_the_plugin(s):
    save(s)
    save(s, sql="SELECT 2")
    plan = plan_of(s, "reader.read", name="orders", rev=1)
    assert plan.features == ("reader", "query")
    (answer,) = plan.answers
    assert (answer.call.operation, answer.report["sql"]) == ("query.text", ORDERS)


def test_a_job_runs_the_text_it_was_planned_with(s):
    save(s)
    Read.after_plan.append(lambda: save(s, sql="SELECT 'changed'"))
    assert ok(s.dispatch("reader.read", name="orders")) == {"sql": ORDERS, "rev": 1}
    assert ok(s.dispatch("query.show", name="orders"))["sql"] == "SELECT 'changed'"


def test_a_plan_that_asks_for_no_query_there_is_fails_before_any_job(s):
    refused(s.dispatch("reader.read", name="orders"), "QUERY_NOT_FOUND")
    save(s)
    refused(s.dispatch("reader.read", name="orders", rev=7), "QUERY_NOT_FOUND")


@pytest.mark.parametrize("operation", ["query.text", "query.show", "query.diff"])
def test_a_tenant_s_plan_never_asks_for_one_of_personal_s_queries(s, operation):
    """Copy to use: refused while planning, whichever operation gives the SQL."""
    with inline_session("personal", modules=MODULES) as personal:
        save(personal)
    res = s.dispatch("reader.read", name="personal:orders", operation=operation)
    e = refused(res, "PERSONAL_NOT_COPIED")
    assert "toft use personal:orders" in e.hint
