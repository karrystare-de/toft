"""`HandlerContext.dispatch_as_called`: the runs module makes a call again as whoever called it,
so a re-run of the owner's is the owner's call, and one a module asks for is that module's. No
other module may use it, and the call meets every refusal its caller's own would."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from toft.contracts import ErrorCategory
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Request,
    Returns,
)

SEEN: list[tuple[str, str | None]] = []  # each call that ran, and its caller


@dataclass(frozen=True, kw_only=True)
class OfParams(Params):
    operation: str = field(metadata={"help": "What to call."})
    params: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})


class Again(Handler):
    """Make a call, as `runs.rerun` does."""

    name = "runs.again"
    module = "runs"
    safety_tier = "S0"
    recorded = False
    params_cls = OfParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        done = self.context.dispatch_as_called(p.operation, **p.params)
        return Outcome(report=dict(done.report))


class Away(Again):
    """Make a call from a thread of its own, where nobody can say whose call it is."""

    name = "runs.away"

    def on_handle(self, request: Request) -> Outcome:
        got: list[str] = []

        def work() -> None:
            done = self.context.dispatch_as_called(request.params.operation, check=False)
            got.append(done.errors[0].code if done.errors else "ran")

        thread = threading.Thread(target=work)
        thread.start()
        thread.join()
        return Outcome(report={"got": got[0]})


@dataclass(frozen=True, kw_only=True)
class InnerParams(Params):
    inner: str | None = field(default=None, metadata={"internal": True})


class Look(Handler):
    """Say who called."""

    name = "shop.look"
    module = "shop"
    safety_tier = "S0"
    params_cls = InnerParams

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome(report={"caller": request.caller})


class Change(Look):
    """Change something."""

    name = "shop.change"
    safety_tier = "S1"


class Part(Look):
    """A step of another operation."""

    name = "shop.part"
    child_only = True


class Load(Look):
    """Take rows."""

    name = "shop.load"
    value_required = "Pass them: s.shop.load(value=table)."


class Many(Look):
    """Open a cursor."""

    name = "shop.many"
    returns = Returns.CURSOR


class Asks(Handler):
    """A plugin's operation that asks for a re-run: the call is the plugin's."""

    name = "shop.asks"
    module = "shop"
    safety_tier = "S0"
    params_cls = OfParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        done = self.context.dispatch("runs.again", operation=p.operation, params=p.params)
        return Outcome(report=dict(done.report))


class Tries(Asks):
    """A plugin's operation that would make a call as the owner."""

    name = "shop.tries"

    def on_handle(self, request: Request) -> Outcome:
        done = self.context.dispatch_as_called(request.params.operation)
        return Outcome(report=dict(done.report))


class Applies(Handler):
    """The executor's module, which applies what a job of the shop's asked for."""

    name = "exec.applies"
    module = "exec"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        done = self.context.dispatch_for("shop", "runs.again", operation="shop.look")
        return Outcome(report=dict(done.report))


SPECS = (
    ModuleSpec("runs", ModuleConfig, (Again, Away)),
    ModuleSpec("shop", ModuleConfig, (Look, Change, Part, Load, Many, Asks, Tries)),
    ModuleSpec("exec", ModuleConfig, (Applies,), executor=lambda context: None),
)


def make(tenant, store) -> Dispatcher:
    SEEN.clear()
    d = Dispatcher(tenant, {}, store)
    for spec in SPECS:
        d.register(spec)
    return d


def refused(result):
    (error,) = result.errors
    assert error.hint and SEEN == []
    return error


def test_a_call_the_owner_asks_for_is_the_owners(tenant, store):
    done = make(tenant, store).dispatch("runs.again", operation="shop.change")
    assert done.ok and SEEN == [("shop.change", None)]
    (run,) = store.started_runs
    assert (run["caller"], run["parent_run_id"]) == (None, None)


def test_a_call_a_module_or_a_job_asks_for_is_that_modules(tenant, store):
    d = make(tenant, store)
    assert d.dispatch("shop.asks", operation="shop.look").report == {"caller": "shop"}
    assert d.dispatch("exec.applies").report == {"caller": "shop"}
    assert [run["caller"] for run in store.started_runs if run["operation"] == "shop.look"] == [
        "shop",
        "shop",
    ]


def test_only_the_runs_module_may(tenant, store):
    d = make(tenant, store)
    error = refused(d.dispatch("shop.tries", operation="shop.look"))
    assert (error.code, error.category) == ("RUNS_MODULE_ONLY", ErrorCategory.PERMISSION)
    assert "self.context.dispatch(" in error.hint
    forged = HandlerContext(d.tenant, ModuleConfig(), "runs", d)  # claims to be the runs module's
    error = refused(forged.dispatch_as_called("shop.look", check=False))
    assert error.code == "NOT_A_HANDLER_CONTEXT"


def test_nor_may_it_outside_a_call_of_its_own(tenant, store):
    """A thread has no call of its own, and the module's latest may be another's: a call that
    nobody can be named for is never the owner's."""
    d = make(tenant, store)
    done = d.dispatch("runs.away", operation="shop.look")
    assert done.report == {"got": "RUNS_MODULE_ONLY"} and SEEN == []


@pytest.mark.parametrize(
    ("operation", "params", "code"),
    [
        ("shop.part", {}, "CHILD_ONLY"),
        ("shop.load", {}, "VALUE_REQUIRED"),
        ("shop.many", {}, "CURSOR_IN_CHILD"),  # nothing could step or close it
        ("shop.look", {"inner": "x"}, "INVALID_PARAMS"),
        ("shop.lok", {}, "UNKNOWN_OPERATION"),
    ],
)
def test_it_meets_the_refusals_of_a_direct_call(tenant, store, operation, params, code):
    done = make(tenant, store).dispatch("runs.again", operation=operation, params=params)
    assert refused(done).code == code


def test_it_meets_those_of_the_tenant(tenant, store):
    archived = make(replace(tenant, archived=True), store)
    done = archived.dispatch("runs.again", operation="shop.change")
    assert refused(done).code == "TENANT_ARCHIVED"
    personal = make(replace(tenant, name="personal", read_only=True), store)
    done = personal.dispatch("runs.again", operation="shop.change")
    assert refused(done).code == "PERSONAL_READ_ONLY"
