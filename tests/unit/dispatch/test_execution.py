"""Where an executor ran a call (`Outcome.placement`, a `Placement`): the report and run
history gain it under keys the handler does not use, and a listing keeps its shape. And a
cursor an executor released with a reason (`release_cursor(id, reason)`): its next step
gets that reason, not a bare CURSOR_NOT_FOUND."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from toft.api import Rows, wrap
from toft.cli.render import plain
from toft.contracts import Issue, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    EXECUTOR_HISTORY_KEYS,
    Dispatcher,
    Handler,
    ModuleSpec,
    Outcome,
    Placement,
    Request,
    Returns,
    RuntimeCall,
)
from toft.dispatch.executor import cursor_not_found

WHERE = Placement(runtime="default", installed="echo", ticket_id="01TICKET")


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    shape: str = "item"


class Show(Handler):
    """A runtime operation whose report the fake executor makes up."""

    name = "r.show"
    module = "r"
    params_cls = ShowParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("count", "runtime")

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in a runtime
        raise AssertionError("a runtime operation ran in main")


class Open(Handler):
    """A runtime operation that leaves a cursor open."""

    name = "r.open"
    module = "r"
    safety_tier = "S0"
    runs_in = "runtime"
    returns = Returns.CURSOR

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in a runtime
        raise AssertionError("a runtime operation ran in main")


R = ModuleSpec("r", ModuleConfig, (Show, Open))
REPORTS: dict[str, dict[str, Any]] = {
    "item": {"count": 2, "path": "a.csv"},
    "own": {"count": 2, "runtime": "the handler's own"},  # the handler uses `runtime` itself
    "listing": {"files": [{"name": "a.csv"}, {"name": "b.csv"}]},
}


class Executor:
    """Reports how it ran each call; keeps a cursor open until it is closed."""

    def __init__(self, context) -> None:
        self.context = context
        self.open: set[str] = set()

    def execute(self, call: RuntimeCall) -> Outcome:
        if call.handler is Open:
            self.open.add(call.request.run_id)
            return Outcome(cursor=call.request.run_id, placement=WHERE)
        return Outcome(report=REPORTS[call.request.params.shape], placement=WHERE)

    def next_batch(self, cursor_id: str, size: int | None) -> Outcome:
        if cursor_id not in self.open:
            raise cursor_not_found(cursor_id)
        return Outcome(cursor=cursor_id, placement=WHERE)

    def close_cursor(self, cursor_id: str) -> Outcome:
        if cursor_id not in self.open:
            raise cursor_not_found(cursor_id)
        self.open.discard(cursor_id)
        return Outcome(report={"rows": 3}, placement=WHERE)

    def drain(self) -> None:
        pass

    def close(self) -> None:
        self.open.clear()


def dispatcher(tenant, store) -> tuple[Dispatcher, list[Executor]]:
    made: list[Executor] = []

    def provide(context) -> Executor:
        made.append(Executor(context))
        return made[-1]

    d = Dispatcher(tenant, {}, store)
    d.register(R)
    d.register(ModuleSpec("exec", ModuleConfig, (), executor=provide))
    return d, made


def test_the_report_and_history_gain_where_the_call_ran(tenant, store):
    d, _ = dispatcher(tenant, store)
    res = d.dispatch("r.show")
    assert dict(res.report) == {"count": 2, "path": "a.csv", **WHERE.report()}
    assert res.executor_keys == ("runtime", "installed", "ticket_id")
    kept = store.results[res.run_id]  # the handler's history keys, and the executor's
    assert dict(kept.report) == {"count": 2, **WHERE.report()}
    assert "executor_keys" not in res.to_dict()  # in-process only: --json shows the report
    assert EXECUTOR_HISTORY_KEYS == ("runtime", "installed", "ticket_id")


def test_a_key_the_handler_uses_keeps_the_handlers_value(tenant, store):
    d, _ = dispatcher(tenant, store)
    res = d.dispatch("r.show", shape="own")
    assert res.report["runtime"] == "the handler's own"
    assert res.executor_keys == ("installed", "ticket_id")
    kept = store.results[res.run_id]
    assert dict(kept.report) == {
        "count": 2,
        "runtime": "the handler's own",
        "installed": "echo",
        "ticket_id": "01TICKET",
    }


def test_a_listing_keeps_its_shape_in_the_api_and_the_cli(tenant, store):
    d, _ = dispatcher(tenant, store)
    res = d.dispatch("r.show", shape="listing")
    rows = wrap(res)
    assert isinstance(rows, Rows) and [r["name"] for r in rows] == ["a.csv", "b.csv"]
    assert rows.result.report["runtime"] == "default"  # still there, beside the rows
    text = plain(res.report, res.own_report())
    assert text.splitlines()[0].split() == ["name"]  # a table, not `files:` lines
    assert "default" not in text
    shown = d.dispatch("r.show")
    item = plain(shown.report, shown.own_report())
    assert "runtime: default" in item  # an item shows where it ran


def test_a_cursors_steps_and_its_run_say_where_it_ran(tenant, store):
    d, _ = dispatcher(tenant, store)
    opened = d.dispatch("r.open")
    assert opened.report["runtime"] == "default" and opened.report["done"] is False
    assert d.next_batch(opened.run_id).report["ticket_id"] == "01TICKET"
    closed = d.close_cursor(opened.run_id)
    assert closed.ok and closed.report["rows"] == 3
    assert dict(store.results[opened.run_id].report) == WHERE.report()  # what history keeps


def idled(cursor_id: str) -> Issue:
    return Issue(
        "CURSOR_NOT_FOUND",
        f"cursor {cursor_id} was closed: it got no request for 5 s",
        f"See what it fetched: toft runs show {cursor_id}.",
    )


def test_a_cursor_released_with_a_reason_gives_it_to_its_next_step(tenant, store):
    d, made = dispatcher(tenant, store)
    opened = d.dispatch("r.open")
    d.release_cursor(opened.run_id, idled(opened.run_id))
    later = d.next_batch(opened.run_id)  # closed first, at the safe point
    assert later.status is Status.FAILED
    (e,) = later.errors
    assert e.code == "CURSOR_NOT_FOUND" and "no request for 5 s" in e.message
    assert store.results[opened.run_id].ok  # its close finished the run
    assert d.close_cursor(opened.run_id).errors[0].message == e.message  # and again
    assert made[0].open == set()


def test_a_cursor_released_without_a_reason_is_plainly_not_found(tenant, store):
    d, _ = dispatcher(tenant, store)
    opened = d.dispatch("r.open")
    d.release_cursor(opened.run_id)
    (e,) = d.next_batch(opened.run_id).errors
    assert e.code == "CURSOR_NOT_FOUND" and "no request" not in e.message


def test_a_reason_for_a_cursor_no_longer_open_is_not_kept(tenant, store):
    d, _ = dispatcher(tenant, store)
    opened = d.dispatch("r.open")
    assert d.close_cursor(opened.run_id).ok
    d.release_cursor(opened.run_id, idled(opened.run_id))  # closed already: nothing to say
    d.close_released()
    (e,) = d.next_batch(opened.run_id).errors
    assert e.code == "CURSOR_NOT_FOUND" and "no request" not in e.message


def test_a_cursor_that_is_released_while_a_call_runs_is_closed_as_that_ends(
    tenant, store, monkeypatch
):
    """Not at the next call: until then it holds its source, and a notebook may be left alone."""
    d, _ = dispatcher(tenant, store)
    opened, real = d.dispatch("r.open").run_id, store.started

    def started(run) -> None:
        d.release_cursor(opened, idled(opened))
        assert d.has_cursor(opened)
        real(run)

    monkeypatch.setattr(store, "started", started)
    d.dispatch("r.show")
    assert not d.has_cursor(opened)


def test_only_the_latest_reasons_are_kept(tenant, store, monkeypatch):
    from toft.dispatch import dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module, "ENDED_KEPT", 2)
    d, _ = dispatcher(tenant, store)
    ids = [d.dispatch("r.open").run_id for _ in range(3)]
    for cursor_id in ids:
        d.release_cursor(cursor_id, idled(cursor_id))
    d.close_released()
    said = ["no request" in d.next_batch(i).errors[0].message for i in ids]
    assert said == [False, True, True]  # the oldest reason was let go


def test_a_placement_names_the_history_keys_and_leaves_out_what_it_lacks():
    assert EXECUTOR_HISTORY_KEYS == ("runtime", "installed", "ticket_id")
    assert Placement(runtime="dev").report() == {"runtime": "dev", "installed": ""}
    assert WHERE.report() == {"runtime": "default", "installed": "echo", "ticket_id": "01TICKET"}
