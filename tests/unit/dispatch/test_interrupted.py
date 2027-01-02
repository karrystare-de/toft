"""Ctrl-C at every step of a call: each run it started ends in history, `cancelled` when it was
stopped, however often it is pressed; and the call ends in KeyboardInterrupt."""

from __future__ import annotations

import itertools
import signal
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import ClassVar

import pyarrow as pa
import pytest

from toft import testing
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    FetchConfig,
    FetchHandler,
    Handler,
    ModuleSpec,
    Outcome,
    _frames,
    cancelled_run,
    dispatcher,
    ended_run,
)
from toft.dispatch.calls import own_temp
from toft.runs.catalog import RunHistory
from toft.testing import Steps, ctrl_c_at, inline_session

STOPPED: list[str] = []  # the calls that Ctrl-C has stopped


class Fine(Handler):
    """Does its work."""

    name = "p.fine"
    module = "p"
    safety_tier = "S0"

    def on_handle(self, request):
        return Outcome()


class Stop(Fine):
    """Is stopped half way."""

    name = "p.stop"

    def on_handle(self, request):
        STOPPED.append(request.run_id)
        signal.raise_signal(signal.SIGINT)
        raise AssertionError("Ctrl-C did not stop it")


class Dropped(Fine):
    """Is stopped by a press that Python drops: it comes in the `__del__` of something it used."""

    name = "p.dropped"

    def on_handle(self, request):
        class Used:
            def __del__(self) -> None:
                signal.raise_signal(signal.SIGINT)

        Used()
        ends = time.monotonic() + 10  # it comes again in a moment
        while time.monotonic() < ends:
            pass
        raise AssertionError("Ctrl-C did not stop it")


class Parent(Fine):
    """Its second child is stopped, or none."""

    name = "p.parent"

    def on_handle(self, request):
        self.context.dispatch("p.fine")
        return Outcome()


class StoppedParent(Fine):
    """Its second child is stopped."""

    name = "p.stopped_parent"

    def on_handle(self, request):
        self.context.dispatch("p.fine")
        self.context.dispatch("p.stop")
        raise AssertionError("Ctrl-C did not stop it")


OPEN: set[object] = set()  # a mark of each source that is read and not closed
STARTED: set[object] = set()  # each handler of `Rows` that is started and not shut down


class Rows(FetchHandler):
    """Three rows, read in main."""

    module = "rows"
    runs_in = "main"

    def on_init(self, context):
        STARTED.add(self)

    def on_shutdown(self):
        STARTED.discard(self)

    def batches(self, params, context):
        mark = object()  # its own: Python may drop one that an earlier test left, any time
        OPEN.add(mark)
        try:
            for i in range(3):
                yield pa.record_batch({"id": pa.array([i])})
        finally:
            OPEN.discard(mark)


@pytest.fixture
def d(tenant, store) -> Dispatcher:
    made = Dispatcher(tenant, {}, store)
    made.register(ModuleSpec("p", ModuleConfig, (Fine, Stop, Dropped, Parent, StoppedParent)))
    made.register(ModuleSpec("rows", FetchConfig, Rows.verbs()))
    for operation in ("p.fine", "p.parent"):  # their handlers are started
        made.dispatch(operation)
    return made


def each_step(call: Callable[[], object], *, once: bool, after: bool) -> Iterator[Steps]:
    """Run `call` for each of its steps, with Ctrl-C pressed at it (`once`), or at it and at all
    that come after. `after`: only the steps since Ctrl-C stopped it are counted."""
    for step in itertools.count():
        STOPPED.clear()
        steps = itertools.count()

        def at(steps=steps, step=step) -> bool:
            if after and not STOPPED:
                return False
            taken = next(steps)
            return taken == step if once else taken >= step

        with ctrl_c_at(at) as got:
            call()
        if not got.pressed:
            assert step > 10  # it has that many, so they were tried
            return
        assert got.stopped, got.pressed
        yield got


def ends(store) -> list[tuple[str, str]]:
    """How each run started since the last look ended, the outermost first."""
    ended = {event[1]: event[0] for event in store.events if event[0] != "started"}
    found = [(e[2], ended.get(e[1], "running")) for e in store.events if e[0] == "started"]
    store.events.clear()
    return found


def test_a_press_that_python_drops_cancels_the_run_as_any_other(d, store):
    ends(store)
    with pytest.raises(KeyboardInterrupt) as stopped:
        d.dispatch("p.dropped")
    assert ends(store) == [("p.dropped", "cancelled")]
    assert cancelled_run(stopped.value) == store.started_runs[-1]["run_id"]


@pytest.mark.parametrize("once", [True, False])
def test_a_press_at_any_step_leaves_no_run_running(d, store, once):
    ends(store)
    for got in each_step(lambda: d.dispatch("p.parent"), once=once, after=False):
        assert all(end in ("finished", "cancelled") for _, end in ends(store)), got.pressed
        d.dispatch("p.fine")
        assert store.started_runs[-1]["parent_run_id"] is None  # nothing of the call is left
        ends(store)


@pytest.mark.parametrize("once", [True, False])
@pytest.mark.parametrize("operation", ["p.stop", "p.stopped_parent"])
def test_more_presses_at_any_step_leave_it_cancelled(d, store, operation, once):
    """The run and the child that Ctrl-C stopped; the child that was done is finished."""
    expected = {
        "p.stop": [("p.stop", "cancelled")],
        "p.stopped_parent": [
            ("p.stopped_parent", "cancelled"),
            ("p.fine", "finished"),
            ("p.stop", "cancelled"),
        ],
    }[operation]
    ends(store)
    for got in each_step(lambda: d.dispatch(operation), once=once, after=True):
        assert ends(store) == expected, got.pressed
        d.dispatch("p.fine")
        assert store.started_runs[-1]["parent_run_id"] is None
        ends(store)


@pytest.mark.parametrize("once", [True, False])
@pytest.mark.parametrize("step", ["next_batch", "close_cursor", "close_cursors"])
def test_a_press_at_any_step_of_a_cursor_leaves_it_open_or_ended(d, store, step, once):
    """A batch's cursor stays when the press came after it; a close always ends it."""
    opened: list[str] = []

    def call() -> None:
        getattr(d, step)(*(() if step == "close_cursors" else opened[-1:]))

    OPEN.clear()
    opened.append(d.dispatch("rows.fetch_many", size=1).run_id)
    for got in each_step(call, once=once, after=False):
        (run,) = [end for name, end in ends(store) if name == "rows.fetch_many"]
        still = d.has_cursor(opened[-1])
        assert (run == "running") == still, got.pressed
        if once:  # its source is closed with it; closing one can be stopped, by more presses
            assert len(OPEN) == still, got.pressed
        if still:
            d.close_cursor(opened[-1])
        ends(store)
        OPEN.clear()
        opened.append(d.dispatch("rows.fetch_many", size=1).run_id)


@pytest.mark.parametrize("size", [1, 3])  # it stays open, or its first batch has every row
def test_a_press_at_any_step_as_a_cursor_opens_leaves_it_open_or_nothing_of_it(d, store, size):
    """In main, whose Dispatcher reads the source, with a handler that is this cursor's own."""

    def call() -> None:
        OPEN.clear()
        STARTED.clear()
        d.dispatch("rows.fetch_many", size=size)

    call()  # its module's context is made once, in steps that are not tried again
    d.close_cursors()
    ends(store)
    for got in each_step(call, once=True, after=False):
        runs = [end for name, end in ends(store) if name == "rows.fetch_many"]
        still = [run["run_id"] for run in store.started_runs if d.has_cursor(run["run_id"])]
        assert runs.count("running") == len(still), got.pressed
        assert (len(OPEN), len(STARTED)) == (len(still), len(still)), got.pressed
        d.close_cursors()
        ends(store)


class Staging(Fine):
    """Is stopped with a file in a temp scope of its own."""

    name = "staging.stop"
    module = "staging"

    def on_handle(self, request):
        with own_temp(self.context, request) as temp:
            (temp.folder / "half.parquet").os_path_to_write().write_bytes(b"half")
            STOPPED.append(request.run_id)
            signal.raise_signal(signal.SIGINT)


def test_more_presses_leave_none_of_its_files():
    """At every step after the first, in storage's own code that removes them too."""
    STOPPED.clear()
    staging = ModuleSpec("staging", ModuleConfig, (Staging,))
    with inline_session(modules=(staging,)) as s:
        with ctrl_c_at(lambda: bool(STOPPED)) as got:
            s.dispatch("staging.stop")
        assert got.stopped and len(got.pressed) > 100
        listed = s.dispatch("storage.list", kind="temp").raise_for_error().report
        assert not listed["scopes"], got.pressed[:20]
        runs = s.dispatch("runs.list", all=True, status="running").raise_for_error().report["runs"]
        assert not runs


@dataclass(frozen=True, kw_only=True)
class EndParams(Params):
    run: str
    status: str


class Kept(Fine):
    """How a planned call ended. Is pressed itself, in the middle of writing it."""

    name = "kept.ended"
    module = "kept"
    params_cls = EndParams
    child_only = True
    pressed: ClassVar[bool] = True
    ends: ClassVar[list[tuple[str, str]]] = []

    def on_handle(self, request):
        if request.params.status == "running":
            return Outcome()
        if self.pressed:
            signal.raise_signal(signal.SIGINT)
        self.ends.append((request.params.run, request.params.status))
        return Outcome()


class Free(Fine):
    """Not planned: makes a call in a thread of its own."""

    name = "kept.free"
    module = "kept"

    def on_handle(self, request):
        with ThreadPoolExecutor(1) as pool:
            return pool.submit(self.context.dispatch, "kept.other").result(30) and Outcome()


class Other(Fine):
    """What it calls, which no plan names."""

    name = "kept.other"
    module = "kept"


class Whole(Fine):
    """Does its work, and says how it ended."""

    name = "kept.whole"
    module = "kept"
    planned_in_main = True
    ends_with = "kept.ended"

    planned_now: ClassVar[bool] = False  # whether its plan was made, since a test looked

    @classmethod
    def plan(cls, params, planner):
        planner.at_end()
        Whole.planned_now = True


class Halved(Whole):
    """Is stopped half way."""

    name = "kept.halved"
    on_handle = Stop.on_handle


@pytest.mark.parametrize(("operation", "ended"), [("whole", "success"), ("halved", "cancelled")])
def test_how_a_planned_call_ended_is_written_whole(operation, ended):
    """However often it is pressed from when the call was stopped, or as its end is written."""
    STOPPED.clear()
    Kept.ends.clear()
    with inline_session(modules=(ModuleSpec("kept", ModuleConfig, (Kept, Whole, Halved)),)) as s:
        with ctrl_c_at(lambda: bool(STOPPED)) as got:
            s.dispatch(f"kept.{operation}")
        assert got.stopped
        listed = s.dispatch("runs.list", all=True, module="kept").raise_for_error()
        (run,) = [r for r in listed.report["runs"] if r["operation"] == f"kept.{operation}"]
        assert not s.dispatch("storage.list", kind="temp").report["scopes"]
    assert Kept.ends == [(run["run_id"], ended)]


# where the Dispatcher holds a planned call's handler to its plan, and lets it go, by file
HOLDS = {
    dispatcher.__file__: ("_run_planned", "_held_to", "_outcome", "_end"),
    _frames.__file__: ("running", "now"),
}


def holds_the_call() -> bool:
    """Whether the step at hand (asked by `ctrl_c_at`) is one of `HOLDS`, for the outermost call
    and for no call that one makes."""
    stack = [frame.f_code for frame, _ in traceback.walk_stack(sys._getframe())]
    code = next(c for c in stack if c.co_filename not in (__file__, testing.__file__))
    own = code.co_name in HOLDS.get(code.co_filename, ())
    return own and sum(c.co_name == "_dispatch" for c in stack) == 1


@pytest.mark.parametrize("once", [True, False])
def test_a_press_at_any_step_of_a_planned_call_leaves_its_end_written_and_no_plan(
    once, monkeypatch
):
    """Its handler is held to its plan from one step to another: a press at either, or between
    them, has its end written all the same, and holds no later call to the plan it had."""
    monkeypatch.setattr(Kept, "pressed", False)
    kept = ModuleSpec("kept", ModuleConfig, (Kept, Whole, Free, Other))
    with inline_session(modules=(kept,)) as s:
        s.dispatch("kept.whole").raise_for_error()
        for step in itertools.count():
            Kept.ends.clear()
            steps = itertools.count()

            def at(steps=steps, step=step) -> bool:
                if not Whole.planned_now or not holds_the_call():
                    return False
                taken = next(steps)
                return taken == step if once else taken >= step

            Whole.planned_now = False
            with ctrl_c_at(at) as got:
                s.dispatch("kept.whole")
            if not got.pressed:
                assert step > 10  # it has that many, so they were tried
                break
            assert got.stopped
            listed = s.dispatch("runs.list", operation="kept.whole", limit=1).raise_for_error()
            (run,) = listed.report["runs"]
            assert Kept.ends == [(run["run_id"], run["status"])], got.pressed[:3]
            assert s.dispatch("kept.free").ok, got.pressed[:3]


class Far(Fine):
    """Runs in a runtime, with a child there."""

    name = "far.parent"
    module = "far"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.child("far.child")

    def on_handle(self, request):
        self.context.dispatch("far.child")
        return Outcome()


class FarChild(Fine):
    """What it runs there."""

    name = "far.child"
    module = "far"
    runs_in = "runtime"


def test_a_press_as_main_records_a_runtime_s_runs_leaves_none_running(monkeypatch):
    """They came with its result: each is started and ended in main's history at once."""
    real = RunHistory.started

    def started(self, run) -> None:
        real(self, run)
        if run.operation == "far.child":
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(RunHistory, "started", started)
    far = ModuleSpec("far", ModuleConfig, (Far, FarChild))
    with inline_session(modules=(far,)) as s:
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("far.parent")
        runs = s.dispatch("runs.list", all=True, module="far").raise_for_error().report["runs"]
    assert {(r["operation"], r["status"]) for r in runs} == {
        ("far.parent", "cancelled"),
        ("far.child", "success"),
    }


def test_it_names_the_run_however_often_it_is_pressed(d, store):
    """The CLI says which run it stopped."""

    def pressed_again(self, run_id, reason, **_kept):
        signal.raise_signal(signal.SIGINT)
        type(store).cancelled(self, run_id, reason)

    store.cancelled = pressed_again.__get__(store)
    with pytest.raises(KeyboardInterrupt) as stopped:
        d.dispatch("p.stopped_parent")
    outermost = next(r for r in store.started_runs if r["operation"] == "p.stopped_parent")
    assert cancelled_run(stopped.value) == outermost["run_id"]


def test_a_call_that_had_ended_before_the_press_was_raised_is_told_of_as_it_ended(d, store, capsys):
    """Whoever pressed takes it for stopped, and would make it again."""

    def pressed(self, result, **kept):
        type(store).finished(self, result, **kept)
        signal.raise_signal(signal.SIGINT)

    store.finished = pressed.__get__(store)
    with pytest.raises(KeyboardInterrupt) as stopped:
        d.dispatch("p.fine")
    done = ended_run(stopped.value, "p.fine")
    assert done.ok and done.operation == "p.fine" and cancelled_run(stopped.value) is None
    assert capsys.readouterr().err == ""  # it only read
    with pytest.MonkeyPatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Fine, "safety_tier", "S1")
        d.dispatch("p.fine")
    said = capsys.readouterr().err
    assert said.startswith("toft: p.fine had ended (success) before it was stopped: what it did")
