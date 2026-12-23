"""What of a job's result goes through the scrubber of its call's secrets, and what never does: the
names toft reads again itself are not taken for a secret whose letters they hold."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from toft.contracts import Call, DeferredGrant, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, HandlerContext, ModuleSpec, Outcome, Request
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.scrubbing import scrubbed_result

GONE = "<redacted>"


@dataclass(frozen=True, kw_only=True)
class NamedParams(Params):
    name: str = "a"
    binds: Mapping[str, Any] = field(default_factory=dict)


class Keep(Handler):
    """A main-side write."""

    name = "probe.keep"
    module = "probe"
    params_cls = NamedParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - never in a runtime
        raise AssertionError("a main-side handler ran in a runtime")


class Read(Handler):
    """A read that is given binds."""

    name = "probe.read"
    module = "probe"
    params_cls = NamedParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Work(Handler):
    """Does `act`, and reports what that gives."""

    name = "probe.work"
    module = "probe"
    params_cls = NamedParams
    safety_tier = "S1"
    runs_in = "runtime"
    report_names = ("tables.*.name", "by_step", "at.step")
    act: Any = None

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=type(self).act(self.context) or {})


PROBE = ModuleSpec("probe", ModuleConfig, (Keep, Read, Work))


def work(make_ticket: Any, act: Any, *values: Any, **grants: Any) -> Any:
    """What the job sends back that does `act` for a call given `values`."""
    Work.act = staticmethod(act)
    binds = {f"v{n}": value for n, value in enumerate(values)}
    run = TicketRun(make_ticket("probe.work", {"binds": binds}, **grants), (PROBE,)).result()
    assert run.outcome.status is Status.SUCCESS, run.outcome.errors
    return run


def test_what_main_planned_of_an_effect_reaches_it_whatever_secret_it_holds(make_ticket):
    """A table `sales.a` in a run that was given `sales`: scrubbed, the effect matched no grant."""
    grant = DeferredGrant(Call("probe", "probe.keep", {"name": "sales.a", "binds": {}}))
    run = work(
        make_ticket,
        lambda context: context.dispatch("probe.keep", name="sales.a").report,
        "sales",
        "name",
        deferred=(grant,),
    )
    (effect,) = run.effects
    assert effect.call.params["name"] == "sales.a"


def test_a_job_that_asks_for_one_write_twice_is_told_so(make_ticket):
    """Main does both, as it was planned to; the second finds what the first made."""
    grants = [
        DeferredGrant(Call("probe", "probe.keep", {"name": name, "binds": {}}))
        for name in ("a", "a", "b")
    ]

    def act(context: HandlerContext) -> dict[str, Any]:
        asked = [dict(context.dispatch("probe.keep", name=n).report) for n in ("a", "b", "a")]
        return {"asked": asked}

    run = work(make_ticket, act, deferred=tuple(grants))
    first = {"deferred": True}
    assert [dict(r) for r in run.outcome.report["asked"]] == [
        first,
        first,
        {**first, "again": True},
    ]
    assert len(run.effects) == 3


def test_what_a_job_names_itself_is_scrubbed_of_an_effect(make_ticket):
    """A folder grant takes the name of any file, so main knows no such text."""
    write = {"scope": "in", "path": "out", "staged": None, "if_exists": "fail"}
    grant = DeferredGrant(Call("probe", "storage.write_file", write), path_under="out")

    @dataclass(frozen=True, kw_only=True)
    class FileParams(Params):
        scope: str
        path: str
        staged: str | None = None
        if_exists: str = "fail"

    class WriteFile(Keep):
        name = "storage.write_file"
        module = "storage"
        params_cls = FileParams

    Work.act = staticmethod(
        lambda context: (
            context.dispatch("storage.write_file", scope="in", path="out/pw123.csv") and {}
        )
    )
    ticket = make_ticket("probe.work", {"binds": {"v": "pw123"}}, deferred=(grant,))
    storage = ModuleSpec("storage", ModuleConfig, (WriteFile,))
    run = TicketRun(ticket, (PROBE, storage)).result()
    assert run.outcome.status is Status.SUCCESS, run.outcome.errors
    assert run.effects[0].call.params["path"] == f"out/{GONE}.csv"
    assert run.effects[0].call.params["scope"] == "in"


def test_the_names_an_operation_says_stand_in_its_report_stay(make_ticket):
    def act(context: HandlerContext) -> dict[str, Any]:
        return {
            "tables": [{"name": "sales.a", "note": "of sales", "sales": 1}],
            "by_step": {"sales": [{"cell": "sales", "sales": 2}]},
            "at": {"step": "sales", "why": "sales"},
            "said": "sales",
            "sales": 3,
        }

    report = work(make_ticket, act, "sales").outcome.report
    assert dict(report["tables"][0]) == {"name": "sales.a", "note": f"of {GONE}", "sales": 1}
    assert [dict(row) for row in report["by_step"]["sales"]] == [{"cell": GONE, GONE: 2}]
    assert dict(report["at"]) == {"step": "sales", "why": GONE}
    assert (report["said"], report["sales"]) == (GONE, 3)


def test_a_result_s_own_fields_stay_and_an_issue_s_code_stays_a_code():
    """A value the call was given may be any word: `internal`, `rows` or a piece of an id."""
    result = {
        "schema_version": 1,
        "run_id": "01JFZ8Q4V6",
        "operation": "probe.work",
        "status": "success",
        "report": {"rows": "internal"},
        "warnings": [{"code": "NO_ROWS", "message": "no rows", "hint": None}],
        "errors": [],
        "metrics": {"rows": 1},
        "classification": "internal",
        "artifacts": ["01JFZ8Q4V6"],
    }

    def scrub(text: str) -> str:
        for word in ("internal", "rows", "ROWS", "success", "01JFZ", "probe"):
            text = text.replace(word, GONE)
        return text

    out = scrubbed_result(result, scrub)
    same = ("schema_version", "run_id", "operation", "status", "classification", "artifacts")
    assert [out[name] for name in (*same, "metrics")] == [
        result[name] for name in (*same, "metrics")
    ]
    assert out["report"] == {GONE: GONE}
    assert out["warnings"] == [{"code": "NO_REDACTED", "message": f"no {GONE}", "hint": None}]


@pytest.mark.parametrize("given", [False, True])
def test_a_value_that_is_no_secret_hides_nothing_unless_the_call_was_given_it(make_ticket, given):
    def act(context: HandlerContext) -> dict[str, Any]:
        context.mark_open("sales", 2026, None, True)
        for value in ("sales", 2026, "hidden"):
            context.dispatch("probe.read", binds={"w": value})
        return {"said": "sales in 2026, and hidden"}

    children = tuple(
        Call("probe", "probe.read", {"name": "a", "binds": {"w": value}})
        for value in ("sales", 2026, "hidden")
    )
    run = work(make_ticket, act, *(["sales"] if given else ["other"]), children=children)
    assert run.outcome.report["said"] == f"{GONE if given else 'sales'} in 2026, and {GONE}"
    # how a call was given it is a bind's own rule, and history keeps none
    assert {record["params"]["binds"] for record in run.child_runs} == {GONE}
