"""A lookup reaches a job only through its ticket: a runtime operation that plans
`ask lookups.get(name)` gets main's answer in its ticket, and the runtime's stand-in for
`lookups.get` answers from there, never from the catalog. The ask alone makes `lookups` one of
the plan's features, so the runtime has the plugin the worker loads to answer. `reader` is a
test module with one such runtime operation."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import ClassVar

import pytest

import toft_lookups
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Planner, Request
from toft.session import Session
from toft.testing import inline_session, plan_of

from .conftest import CURRENCY, ok, put, refused


@dataclass(frozen=True, kw_only=True)
class ReadParams(Params):
    name: str = field(metadata={"help": "The lookup the plan asks for."})
    other: str = field(default="", metadata={"help": "A lookup the job asks, never planned."})


class Read(Handler):
    """Read a lookup in a job, as a plugin's runtime operation does."""

    name = "reader.read"
    module = "reader"
    params_cls = ReadParams
    safety_tier = "S0"
    runs_in = "runtime"
    after_plan: ClassVar[list] = []  # what a test runs once main has planned the call

    @classmethod
    def plan(cls, params: ReadParams, planner: Planner) -> None:
        planner.ask("lookups.get", name=params.name)
        for step in cls.after_plan:
            step()

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        got = self.context.dispatch("lookups.get", name=p.other or p.name)
        return Outcome(report={"value": got.report["value"]})


@dataclass(frozen=True, kw_only=True)
class AgainParams(Params):
    run: str = field(metadata={"help": "The run to make again."})


class ReadAgain(Handler):
    """Make a run again, as another plugin's operation would."""

    name = "reader.again"
    module = "reader"
    params_cls = AgainParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        got = self.context.dispatch("runs.rerun", run_id=request.params.run)
        return Outcome(report={"value": got.report["value"]})


READER = ModuleSpec("reader", ModuleConfig, (Read, ReadAgain))


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_lookups.MODULE, READER)) as session:
        yield session
    Read.after_plan.clear()


def test_the_plan_carries_the_value_in_its_answer(s):
    put(s, "currency", CURRENCY)
    plan = plan_of(s, "reader.read", name="currency")
    assert plan.features == ("reader", "lookups")  # the worker loads lookups to answer
    (answer,) = plan.answers
    assert (answer.call.module, answer.call.operation) == ("reader", "lookups.get")
    assert answer.report["value"] == CURRENCY and not answer.secret


def test_the_job_gets_the_value_from_its_ticket_never_from_the_catalog(s):
    put(s, "currency", CURRENCY)
    path = TenantContext.at(toft_home(), "t").catalog_path("lookups")

    def change_it_in_main() -> None:  # after the plan asked: the job must not see this
        with sqlite3.connect(path) as con:
            con.execute("UPDATE lookups SET value = '\"changed\"' WHERE name = 'currency'")
        con.close()

    Read.after_plan.append(change_it_in_main)
    assert ok(s.dispatch("reader.read", name="currency")).report["value"] == CURRENCY
    assert ok(s.dispatch("lookups.get", name="currency")).report["value"] == "changed"


def test_a_lookup_the_plan_did_not_ask_for_is_not_granted(s):
    put(s, "currency", CURRENCY)
    put(s, "branch", {"001": 10})
    refused(s.dispatch("reader.read", name="currency", other="branch"), "NOT_GRANTED")


def test_planning_a_missing_lookup_fails_before_any_job(s):
    out = refused(s.dispatch("reader.read", name="curency"), "LOOKUP_NOT_FOUND")
    assert "toft lookups list" in out.errors[0].hint


def test_a_plan_from_a_tenant_never_asks_for_one_of_personal_s_lookups(s):
    """Copy to use: a tenant's runs and jobs depend on its own lookups only, so a plan that
    asks for personal's is refused while planning, with the command that copies it here."""
    with inline_session("personal", modules=(toft_lookups.MODULE,)) as personal:
        put(personal, "rates", CURRENCY)
    out = refused(s.dispatch("reader.read", name="personal:rates"), "PERSONAL_NOT_COPIED")
    assert "toft lookups copy personal:rates" in out.errors[0].hint
    assert ok(s.dispatch("lookups.get", name="personal:rates")).report["value"] == CURRENCY
    ok(s.dispatch("lookups.copy", name="personal:rates"))
    assert ok(s.dispatch("reader.read", name="rates")).report["value"] == CURRENCY


def test_a_read_of_personal_s_is_made_again_for_the_person_alone(s):
    """The owner's re-run is the owner's own read; a plugin that asks for one gets no more than
    it would by asking for the lookup itself."""
    with inline_session("personal", modules=(toft_lookups.MODULE,)) as personal:
        put(personal, "rates", CURRENCY)
    first = ok(s.dispatch("lookups.get", name="personal:rates")).run_id
    assert ok(s.dispatch("runs.rerun", run_id=first)).report["value"] == CURRENCY
    refused(s.dispatch("reader.again", run=first), "PERSONAL_NOT_COPIED")
