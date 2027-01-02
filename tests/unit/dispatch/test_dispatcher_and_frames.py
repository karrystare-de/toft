"""A Dispatcher and its calls in progress (`_frames.py`; `test_frames.py` has that one by itself):
which contexts it takes, that a call's clean-up is still in it, and that another thread ends one."""

from __future__ import annotations

import contextlib
import gc
import itertools
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import pytest

from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.interrupts import stop_if_told
from toft.dispatch import Dispatcher, Handler, HandlerContext, ModuleSpec, Outcome, Request
from toft.dispatch.dispatcher import FinishedJob
from toft.testing import ctrl_c_at

from .conftest import Acme, LoginParams, RecordingStore, op

MET = "met-as-it-cleaned-up"  # a secret that no param holds


def cleans_up(self: Handler, request: Request) -> Outcome:
    """It fails; its clean-up asks the vault, makes a call, and says the secret, on a thread too."""
    try:
        raise RuntimeError
    finally:
        self.context.mark_secret(MET)
        self.context.dispatch("a.child")
        with ThreadPoolExecutor(1) as pool:
            pool.submit(self.context.dispatch, "a.child").result(30)
        print(f"closed the login {MET}", file=sys.stderr)


@pytest.fixture
def store() -> RecordingStore:
    made = RecordingStore()
    made.max_log_bytes = 1000
    return made


def dispatcher(tenant: Acme, store: RecordingStore, *handlers: type[Handler]) -> Dispatcher:
    """One with the module `a`, which has the executor, and with `handlers` in it."""
    made = Dispatcher(tenant, {}, store)
    given = {
        op("a.gives", on_handle=lambda self, request: Outcome(value=self.context)),
        op("a.child"),
        *handlers,
    }
    made.register(ModuleSpec("a", ModuleConfig, tuple(given), executor=lambda context: None))
    return made


@pytest.fixture
def d(tenant: Acme, store: RecordingStore) -> Iterator[Dispatcher]:
    with dispatcher(tenant, store, op("a.cleans_up", on_handle=cleans_up)) as made:
        yield made


# -- a context that is none of its ---------------------------------------------------------------


def entered(block: contextlib.AbstractContextManager[Any]) -> None:
    with block:
        pass


JOB = FinishedJob("JOB", "a.child", "acme", datetime(2027, 1, 4, tzinfo=UTC))
TAKES: dict[str, Callable[[Dispatcher, HandlerContext], Any]] = {
    "planner_for": lambda d, c: d.planner_for(c, "a"),
    "at_home": lambda d, c: entered(d.at_home(c)),
    "mark_secret": lambda d, c: d.mark_secret(c, MET),
    "mark_planned": lambda d, c: d.mark_planned(c, LoginParams(password=MET)),
    "secrets_of": lambda d, c: d.secrets_of(c),
    "mark_names": lambda d, c: d.mark_names(c, (MET,)),
    "waits_for": lambda d, c: entered(d.waits_for(c, lambda: None)),
    "mark_open": lambda d, c: d.mark_open(c, (MET,)),
    "drop_day": lambda d, c: d.drop_day(c, "day"),
    "dispatch_as_called": lambda d, c: d.dispatch_as_called(c, "a.child").raise_for_error(),
    "at_level": lambda d, c: entered(d.at_level(c, "beta")),
    "tally_level": lambda d, c: d.tally_level(c, "beta", {}),
    "elsewhere": lambda d, c: d.elsewhere(c, [MET]),
    "dispatch_child": lambda d, c: d.dispatch_child(c, "a.child").raise_for_error(),
    "read_child": lambda d, c: d.read_child(c, "a.child").raise_for_error(),
    "dispatch_for": lambda d, c: d.dispatch_for(c, "b", "a.child").raise_for_error(),
    "record_imported": lambda d, c: d.record_imported(c, "R", ()),
    "finish_job": lambda d, c: d.finish_job(c, JOB, Outcome),
}


def another_s(d: Dispatcher, tenant: Acme, store: RecordingStore) -> HandlerContext:
    """The context that the same module has of another Dispatcher, for the same tenant."""
    return dispatcher(tenant, store).dispatch("a.gives").value


def made_by_hand(d: Dispatcher, tenant: Acme, store: RecordingStore) -> HandlerContext:
    return HandlerContext(tenant, ModuleConfig(), "a", d)


@pytest.mark.parametrize("forged", [another_s, made_by_hand])
@pytest.mark.parametrize("takes", TAKES)
def test_a_context_that_it_did_not_give_is_refused_wherever_it_takes_one(
    d, tenant, store, takes, forged
):
    d.dispatch("a.gives").raise_for_error()  # its module has one here
    context = forged(d, tenant, store)
    store.events.clear()
    with pytest.raises(HandlerError) as raised:
        TAKES[takes](d, context)
    assert raised.value.code == "NOT_A_HANDLER_CONTEXT"
    assert raised.value.message == (
        "a call as module 'a' came with a context this Dispatcher did not give"
    )
    assert store.events == []  # nothing ran


def test_the_one_it_gave_is_taken_everywhere_until_it_is_closed(d):
    """So what the test above is refused is the context, and nothing else of the call."""
    context = d.dispatch("a.gives").value
    later = {"dispatch_as_called", "at_level", "tally_level", "elsewhere", "record_imported"}
    for name, takes in TAKES.items():
        if name not in later:  # these ask next whose call this is, and there is none
            takes(d, context)
    d.close()
    with pytest.raises(HandlerError) as raised:
        d.mark_secret(context, MET)
    assert raised.value.code == "NOT_A_HANDLER_CONTEXT"


# -- a call is in progress until all of it is over -----------------------------------------------


def test_what_a_call_meets_and_makes_as_it_cleans_up_is_its_own(d, store):
    res = d.dispatch("a.cleans_up")
    assert res.errors[0].code == "UNEXPECTED_ERROR"
    parents = [run["parent_run_id"] for run in store.started_runs]
    assert parents == [None, res.run_id, res.run_id]
    assert store.logs[res.run_id].text == "closed the login <redacted>\n"
    assert MET not in repr(store.given)


@pytest.mark.parametrize("called", ["a.asks", "a.calls_it"])
def test_what_a_child_writes_on_a_thread_that_its_caller_started_is_in_the_call_s_log(
    tenant, store, called
):
    """That thread has no call, so nothing else catches what is written there. It is so too where
    its caller is a child itself, whose run does not keep the log."""

    def says(self: Handler, request: Request) -> Outcome:
        print("said by the child", file=sys.stderr)
        return Outcome()

    def asks(self: Handler, request: Request) -> Outcome:
        with ThreadPoolExecutor(1) as pool:
            pool.submit(self.context.dispatch, "a.says").result(30).raise_for_error()
        return Outcome()

    def calls_it(self: Handler, request: Request) -> Outcome:
        self.context.dispatch("a.asks").raise_for_error()
        return Outcome()

    handles = {"a.says": says, "a.asks": asks, "a.calls_it": calls_it}
    made = (op(name, on_handle=handle) for name, handle in handles.items())
    with dispatcher(tenant, store, *made) as d:
        run_id = d.dispatch(called).raise_for_error().run_id
    assert store.logs[run_id].text == "said by the child\n"


def test_nothing_of_a_call_is_left_on_a_thread_that_joined_it(tenant, store):
    """One thread of a pool serves many calls: the next one's child must not be the last one's."""
    with ThreadPoolExecutor(1) as pool:

        def asks(self: Handler, request: Request) -> Outcome:
            pool.submit(self.context.dispatch, "a.child").result(30)
            return Outcome()

        with dispatcher(tenant, store, op("a.asks", on_handle=asks)) as d:
            runs = [d.dispatch("a.asks").run_id, d.dispatch("a.asks").run_id]
            alone = pool.submit(d.dispatch, "a.child").result(30)
    parents = {run["run_id"]: run["parent_run_id"] for run in store.started_runs}
    assert parents.pop(alone.run_id) is None
    assert [*parents.values()] == [None, runs[0], None, runs[1]]


def test_a_press_at_any_step_of_a_child_s_call_leaves_main_in_no_call_of_another_thread(
    tenant, store
):
    """Main uses a context outside any call, while a thread is in one of that module's: so the child
    is that one's, and nothing that main does next may be."""
    inside, over = threading.Event(), threading.Event()

    def waits(self: Handler, request: Request) -> Outcome:
        inside.set()
        assert over.wait(60)
        return Outcome()

    own = op("a.own", child_only=True, session_runs=True)
    with (
        dispatcher(tenant, store, own, op("a.waits", on_handle=waits)) as d,
        ThreadPoolExecutor(1) as pool,
    ):
        context = d.dispatch("a.gives").value
        other = pool.submit(d.dispatch, "a.waits")
        try:
            assert inside.wait(30)
            for step in itertools.count():
                steps = itertools.count()
                with ctrl_c_at(lambda steps=steps, step=step: next(steps) == step) as got:
                    context.dispatch("a.child").raise_for_error()
                d.session_call("a.own").raise_for_error()
                assert store.started_runs[-1]["parent_run_id"] is None, got.pressed
                if not got.pressed:
                    break
        finally:
            over.set()
        waited = other.result(30).run_id
    assert step > 100
    assert store.started_runs[-2]["parent_run_id"] == waited


# -- what ends one from outside ------------------------------------------------------------------


def test_another_thread_ends_what_waits_in_a_call_as_a_press_does(tenant, store):
    waits = threading.Event()

    def wait(self: Handler, request: Request) -> Outcome:
        waits.set()
        ends = time.monotonic() + 30
        while time.monotonic() < ends:  # as a query's wait does, and the executor's
            stop_if_told()
        raise AssertionError("nothing stopped it")

    def ends(d: Dispatcher) -> None:
        assert waits.wait(30)
        d.interrupt()

    with (
        dispatcher(tenant, store, op("a.waits", on_handle=wait)) as d,
        ThreadPoolExecutor(1) as pool,
    ):
        told = pool.submit(ends, d)
        with pytest.raises(KeyboardInterrupt):
            d.dispatch("a.waits")
        told.result(30)
    assert store.events[-1][::2] == ("cancelled", "KeyboardInterrupt")


def test_a_closed_dispatcher_goes_at_once_and_waits_for_no_garbage_collector(tenant, store):
    """Nothing that it has keeps it: a console opens and closes many in a day."""
    d = dispatcher(tenant, store)
    d.dispatch("a.child").raise_for_error()
    here, was = weakref.ref(d), gc.isenabled()
    gc.disable()
    try:
        d.close()
        del d
        assert here() is None
    finally:
        if was:
            gc.enable()
