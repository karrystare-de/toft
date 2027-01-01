"""A Dispatcher and its history (`_history.py`; `test_history.py` has that one by itself): when it
writes what of a call, that a store which fails stops none, and that no secret reaches one."""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
import signal
import sys
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from typing import Any

import pytest

import toft.dispatch
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request, cancelled_run
from toft.dispatch import dispatcher as dispatcher_file
from toft.dispatch.executor import RuntimeCall
from toft.testing import ctrl_c_at

from .conftest import Acme, WholeStore, op

MET = "met-by-the-child"  # a secret that no param holds


class Gateway:
    """Another level, where each operation does what `there` does."""

    def __init__(self, there: Callable[[], None] = lambda: None) -> None:
        self.there = there

    @contextlib.contextmanager
    def open(self, level: str, *, dry_run: bool = False) -> Iterator[Callable[..., Any]]:
        def run(operation: str, value: Any, params: Mapping[str, Any]) -> ExecutionResult:
            self.there()
            said = Issue("SAID", f"saw {MET}")
            return ExecutionResult(
                run_id="THERE", operation=operation, status=Status.SUCCESS, warnings=(said,),
                report={"said": MET, "untold": 1},
            )  # fmt: skip

        yield run


class Runtime:
    """An executor whose runtime ran two calls for each of its own."""

    def __init__(self, context: Any) -> None:
        self.context = context

    def execute(self, call: RuntimeCall) -> Outcome:
        now, run_id = datetime.now(UTC).isoformat(), call.request.run_id
        records = [
            {
                "run_id": name, "operation": "a.child", "params": {}, "started_at": now,
                "finished_at": now, "caller": "a", "parent_run_id": None, "reason": "stopped",
            }
            for name in ("ONE", "TWO")
        ]  # fmt: skip
        notes = self.context.dispatcher.record_imported(self.context, run_id, records)
        return Outcome(warnings=tuple(notes))

    def drain(self) -> None: ...

    def close(self) -> None: ...


class Leaving(Runtime):
    """It leaves a call for the end of the one it ran, and Ctrl-C comes as that begins."""

    def __init__(self, context: Any, did: list[bool]) -> None:
        super().__init__(context)
        self.did = did

    def execute(self, call: RuntimeCall) -> Outcome:
        def left(whole: bool) -> None:
            signal.raise_signal(signal.SIGINT)
            self.context.dispatch("a.child")  # a press stops a call like it, anywhere else
            self.did.append(whole)

        call.after_end.append(left)
        return Outcome()


def marks(self: Handler, request: Request) -> Outcome:
    self.context.mark_secret(MET)
    return Outcome()


def parent(self: Handler, request: Request) -> Outcome:
    """It says what its child met, everywhere a handler can say something."""
    child = self.context.dispatch("a.child")
    print(f"printed {MET}", file=sys.stderr)
    warnings = (*child.warnings, Issue("SAID", f"warned of {MET}", f"change {MET}"))
    return Outcome(report={"said": MET, "untold": 1}, warnings=warnings)


def names(self: Handler, request: Request) -> Outcome:
    self.context.dispatch("a.child")
    return Outcome(report={"said": MET, "table": f"of_{MET}"})


def fails(self: Handler, request: Request) -> Outcome:
    self.context.dispatch("a.child")
    raise HandlerError(ErrorCategory.EXTERNAL, "DOWN", f"login {MET} refused", f"change {MET}")


def stopped(self: Handler, request: Request) -> Outcome:
    self.context.dispatch("a.child")
    print(f"printed {MET}", file=sys.stderr)
    raise KeyboardInterrupt


def elsewhere(self: Handler, request: Request) -> Outcome:
    self.context.mark_secret(MET)
    with self.context.at_level("beta") as there:
        done = there.dispatch("a.parent", check=False)
    return Outcome(warnings=tuple(w for w in done.warnings if w.code != "SAID"))


A = ModuleSpec(
    "a",
    ModuleConfig,
    (
        op("a.child", on_handle=marks),
        op("a.parent", on_handle=parent, history_keys=("said",)),
        op(
            "a.names",
            on_handle=names,
            history_keys=("said", "table"),
            result_names=("report.table",),
        ),
        op("a.fails", on_handle=fails),
        op("a.stopped", on_handle=stopped),
        op("a.far", runs_in="runtime"),
        op("a.mends", level_may_be_gone=True),
        op("a.mends_stopped", level_may_be_gone=True, on_handle=stopped),
    ),
    executor=Runtime,
)
TENANT = ModuleSpec("tenant", ModuleConfig, (op("tenant.elsewhere", on_handle=elsewhere),))


@pytest.fixture
def store() -> WholeStore:
    made = WholeStore()
    made.max_log_bytes = 1000
    return made


@pytest.fixture
def d(tenant: Acme, store: WholeStore) -> Iterator[Dispatcher]:
    with Dispatcher(tenant, {}, store, gateway=Gateway()) as made:
        made.register(A)
        made.register(TENANT)
        yield made


def told(store: WholeStore) -> list[str]:
    """What it was told of each run, in order."""
    return [method for method in store.methods() if method not in ("kept_open", "let_go")]


# -- when ----------------------------------------------------------------------------------------


def test_history_is_open_from_the_start_of_a_call_to_its_end_and_its_child_s_lies_within(d, store):
    d.dispatch("a.parent").raise_for_error()
    child = ["kept_open", "started", "finished", "let_go"]
    assert store.methods() == ["kept_open", "started", *child, "finished", "let_go"]


@pytest.mark.parametrize(
    ("operation", "then"), [("a.mends", ["finished"]), ("a.mends_stopped", ["cancelled"])]
)
def test_a_run_of_a_level_that_was_gone_begins_once_its_call_brought_it_back(
    d, store, operation, then
):
    """A restore: there is no history as it begins. Nobody is told that there was none."""
    store.fails["started"] = iter([OSError()])
    with contextlib.suppress(KeyboardInterrupt):
        assert d.dispatch(operation).warnings == ()
    own = [
        call for call in store.given if call[0] == "started" and call[1][0].operation == operation
    ]
    assert len(own) == 2 and own[0] == own[1]
    assert told(store)[-2:] == ["started", *then]


def test_a_run_of_any_other_level_is_not_begun_again(d, store):
    store.fails["started"] = iter([OSError()])
    assert [w.code for w in d.dispatch("a.child").warnings] == ["RUN_NOT_RECORDED"]
    assert told(store) == ["started", "finished"]


@pytest.mark.parametrize("fails", [False, True])
def test_what_is_left_for_the_end_comes_after_it_and_no_press_breaks_it_off(tenant, store, fails):
    """It hears whether the end was kept: a job's answer stays on disk until it is."""
    did: list[bool] = []
    if fails:
        store.fails["finished"] = iter([OSError(), OSError()])  # an end is tried twice
    leaving = dataclasses.replace(A, executor=lambda context: Leaving(context, did))
    with Dispatcher(tenant, {}, store) as d:
        d.register(leaving)
        with pytest.raises(KeyboardInterrupt):
            d.dispatch("a.far")
    assert did == [not fails]
    ends = ["finished"] * (2 if fails else 1)
    assert told(store) == ["started", *ends, "started", "finished"]


# -- a store that fails --------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["started", "finished"])
@pytest.mark.parametrize("operation", ["a.parent", "tenant.elsewhere"])
def test_a_call_stands_when_its_store_fails_and_says_so(d, store, operation, method):
    """And so does what it runs, here or at another level."""
    store.fails[method] = itertools.repeat(OSError("E:/a path"))
    done = d.dispatch(operation)
    assert done.ok
    # the one that it ran hands its own on here, and then comes the call's
    notes = [w for w in done.warnings if w.code != "SAID"]
    assert [w.code for w in notes] == ["RUN_NOT_RECORDED"] * 2
    assert "a path" not in repr(notes)


@pytest.mark.parametrize("method", ["started", "cancelled"])
def test_a_runtime_s_runs_that_could_not_be_kept_are_told_of_once(d, store, method):
    works = [None] if method == "started" else []  # the call's own run
    store.fails[method] = iter([*works, OSError(), OSError()])
    assert [w.code for w in d.dispatch("a.far").warnings] == ["RUN_NOT_RECORDED"]


def test_ctrl_c_stays_ctrl_c_when_the_store_can_not_be_told_of_it(d, store, caplog):
    store.fails["cancelled"] = itertools.repeat(OSError())
    with pytest.raises(KeyboardInterrupt) as pressed:
        d.dispatch("a.stopped")
    assert cancelled_run(pressed.value) == store.started_runs[0]["run_id"]
    assert caplog.messages == ["run history: cancelled failed (OSError)"]


def test_a_call_at_another_level_that_was_stopped_ends_cancelled_here_too(tenant, store):
    def press() -> None:
        raise KeyboardInterrupt

    with Dispatcher(tenant, {}, store, gateway=Gateway(press)) as d:
        d.register(A)
        d.register(TENANT)
        with pytest.raises(KeyboardInterrupt) as pressed:
            d.dispatch("tenant.elsewhere")
    call, there = (run["run_id"] for run in store.started_runs)
    assert store.events[2:] == [
        ("cancelled", there, "KeyboardInterrupt"), ("cancelled", call, "KeyboardInterrupt"),
    ]  # fmt: skip
    assert cancelled_run(pressed.value) == call


# -- what it is given ----------------------------------------------------------------------------


@pytest.mark.parametrize("operation", ["a.parent", "a.fails", "a.stopped", "tenant.elsewhere"])
def test_a_secret_that_a_child_met_is_in_nothing_the_store_is_given(d, store, operation):
    with contextlib.suppress(KeyboardInterrupt):
        d.dispatch(operation)
    assert len(told(store)) == 4  # two runs, each with its end
    assert "<redacted>" in repr(store.given)  # so it was there
    assert MET not in repr(store.given)


def test_a_name_that_a_result_says_is_kept_though_a_secret_is_in_it(d, store):
    """As it says itself (`Handler.result_names`): toft looks the table up by it."""
    kept = store.results[d.dispatch("a.names").run_id]
    assert dict(kept.report) == {"said": "<redacted>", "table": f"of_{MET}"}


def test_a_press_at_any_step_of_a_call_at_another_level_leaves_no_run_running(d, store):
    """Its own run and the one it has of what runs there: each that began has an end, one."""
    d.dispatch("tenant.elsewhere")  # its handler is started
    for step in itertools.count():
        store.events.clear()
        steps = itertools.count()

        with ctrl_c_at(lambda steps=steps, step=step: next(steps) == step) as got:
            d.dispatch("tenant.elsewhere")
        if not got.pressed:
            break
        began, ended = (
            [run for method, run, _ in store.events if (method == "started") is which]
            for which in (True, False)
        )
        assert sorted(began) == sorted(ended), got.pressed[:3]
    assert step > 100  # it has that many, so they were tried


def test_of_what_ran_at_another_level_history_keeps_what_it_keeps_of_it_here(d, store):
    d.dispatch("tenant.elsewhere").raise_for_error()
    (kept,) = [one for one in store.results.values() if one.operation == "a.parent"]
    assert dict(kept.report) == {"said": "<redacted>"}
    assert kept.run_id == store.started_runs[1]["run_id"] != "THERE"


def test_nothing_but_its_history_has_the_store(d, store):
    assert all(held is not store for held in vars(d).values())


@pytest.mark.parametrize("name", ["RunStore", "RunStart", "NullRunStore", "Opener", "runs_told"])
def test_what_a_store_is_made_with_comes_from_where_it_did(name):
    assert getattr(dispatcher_file, name) is getattr(toft.dispatch, name)
