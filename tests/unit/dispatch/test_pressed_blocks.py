"""Ctrl-C at every step of a handler that enters a block of toft's: what the block puts on is off
once the call is over. A handler is what a press stops, so nothing around the block holds the press
back."""

from __future__ import annotations

import contextlib
import io
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Request,
)
from toft.dispatch.calls import own_temp
from toft.dispatch.dispatcher import FinishedJob
from toft.dispatch.files import onto_disk
from toft.dispatch.finishing import said_when_slow
from toft.dispatch.runlog import scrubbed

from ..pressing import in_a_call, pressed, pressed_at_each_step
from .conftest import Acme, RecordingStore, op


def module(*handlers: type[Handler]) -> ModuleSpec:
    """The module `a`, which has the executor, and `handlers` in it."""
    own = (
        op("a.gives", on_handle=lambda self, request: Outcome(value=self.context)),
        op("a.child"),
        op("a.own", child_only=True, session_runs=True),
    )
    return ModuleSpec("a", ModuleConfig, (*own, *handlers), executor=lambda context: None)


@pytest.fixture
def store() -> RecordingStore:
    made = RecordingStore()
    made.max_log_bytes = 1000
    return made


def parent_of(store: RecordingStore, call: Callable[[], object]) -> str | None:
    call()
    return store.started_runs[-1]["parent_run_id"]


def in_no_call(d: Dispatcher, context: HandlerContext, store: RecordingStore) -> bool:
    """Whether what main does next is no child of a call that is over, nor what a thread does that
    is in no call."""
    with ThreadPoolExecutor(1) as pool:
        ours = parent_of(store, lambda: d.session_call("a.own").raise_for_error())
        theirs = parent_of(store, lambda: pool.submit(context.dispatch, "a.child").result(30))
    return (ours, theirs) == (None, None)


@pytest.mark.parametrize("again", [False, True])
def test_a_press_as_a_call_uses_what_is_the_tenant_s_own_leaves_main_in_no_call(
    tenant: Acme, store: RecordingStore, again: bool
):
    """A read of personal's from a tenant's session runs in both of their Dispatchers, and main
    stayed in the tenant's: each call after it was the dead one's child, and had no log."""

    @pressed
    def reads(self: Handler, request: Request) -> Outcome:
        with self.context.at_home():
            return Outcome()

    with Dispatcher(tenant, {}, store) as home, Dispatcher(tenant, {}, store, home=home) as d:
        home.register(module())
        d.register(module(op("a.reads", on_handle=reads)))
        context = home.dispatch("a.gives").value
        d.dispatch("a.reads").raise_for_error()
        for got in pressed_at_each_step(lambda: d.dispatch("a.reads"), again=again):
            assert in_no_call(home, context, store), got.pressed


@dataclass(frozen=True, kw_only=True)
class EndParams(Params):
    run: str
    status: str


def test_a_press_as_a_job_is_finished_leaves_it_whole_or_to_be_finished(
    tenant: Acme, store: RecordingStore
):
    """One whose main is gone. What ends it in history comes last, once all else was told, and it is
    finished again until then."""
    told: list[tuple[str, str]] = []

    def hears(self: Handler, request: Request) -> Outcome:
        told.append((request.params.run, request.params.status))
        return Outcome()

    @pressed
    def finish(self: Handler, request: Request) -> Outcome:
        job = FinishedJob(
            "JOB", "a.job", "acme", datetime(2027, 1, 4, tzinfo=UTC), log=("it said\n",), at_end={}
        )
        done = Outcome(report={"rows": 1})
        self.context.dispatcher.finish_job(self.context, job, lambda: done)
        return Outcome()

    handlers = (
        op("a.finish", on_handle=finish, recorded=False),
        op("a.job", planned_in_main=True, ends_with="a.told", history_keys=("rows",)),
        op("a.told", params_cls=EndParams, on_handle=hears, child_only=True),
    )
    with Dispatcher(tenant, {}, store) as d:
        d.register(module(*handlers))
        context = d.dispatch("a.gives").value
        d.dispatch("a.finish").raise_for_error()
        for got in pressed_at_each_step(lambda: d.dispatch("a.finish")):
            whole = store.results.pop("JOB", None), store.logs.pop("JOB", None)
            if whole[0] is not None:
                assert (whole[0].report, whole[1].text) == ({"rows": 1}, "it said\n"), got.pressed
                assert told[-1:] == [("JOB", "success")], got.pressed
            assert ("cancelled", "JOB") not in [event[:2] for event in store.events], got.pressed
            assert in_no_call(d, context, store), got.pressed
            store.events.clear()
            told.clear()
            if whole[0] is None:
                d.dispatch("a.finish").raise_for_error()
                assert store.results.pop("JOB").report == {"rows": 1}, got.pressed
                assert told == [("JOB", "success")], got.pressed
                told.clear()


class Rows(FetchHandler):
    """Two rows."""

    module = "rows"
    runs_in = "main"

    def batches(self, params, context):
        for number in range(2):
            yield pa.record_batch({"id": pa.array([number])})


def test_a_press_as_an_open_cursor_is_served_leaves_main_in_no_call(
    tenant: Acme, store: RecordingStore
):
    """No press reaches a runtime of its own, but one does where the runtime is main's process."""
    with Dispatcher(tenant, {}, store) as d:
        d.register(module())
        d.register(ModuleSpec("rows", FetchConfig, Rows.verbs()))
        context = d.dispatch("a.gives").value
        opened = d.dispatch("rows.fetch_many", size=1)

        def serve() -> None:
            with d.serving_cursor(opened.run_id):
                pass

        for got in pressed_at_each_step(in_a_call(serve)):
            assert in_no_call(d, context, store), got.pressed


# -- the blocks that a handler enters --------------------------------------------------------------

ON: set[str] = set()  # what the blocks here put on and did not take off
OPENED: list[io.BytesIO] = []


@contextlib.contextmanager
def put_on(name: str) -> Iterator[Any]:
    ON.add(name)
    try:
        yield None
    finally:
        ON.discard(name)


class Gateway:
    """The way to another level, which is on while it is open."""

    def open(self, level: str, *, dry_run: bool = False) -> AbstractContextManager[Any]:
        return put_on(f"a session at {level}")

    def tally(self, level: str, params: Mapping[str, Any]) -> list[Any]:
        raise NotImplementedError


class AskedForATemp:
    """The context of a handler that asks for a folder of its own, which storage makes."""

    def __init__(self) -> None:
        self.dispatcher = SimpleNamespace(session_id="a", own_temps={})

    def dispatch(self, operation: str, **params: Any) -> ExecutionResult:
        (ON.add if operation == "storage.temp_create" else ON.discard)("a temp scope")
        report = {"scope": "a", "path": "a"}
        return ExecutionResult(
            run_id="RUN", operation=operation, status=Status.SUCCESS, report=report
        )


TEMPS = AskedForATemp()


class Staged:
    """A file in a call's temp scope."""

    name = "rows.csv"

    def open(self, mode: str) -> io.BytesIO:
        OPENED.append(io.BytesIO())
        return OPENED[-1]


class Opens(Handler):
    """Opens something as it starts, and holds it until its Dispatcher is closed."""

    name = "b.opens"
    module = "b"
    safety_tier = "S0"

    def on_init(self, context: HandlerContext) -> None:
        ON.add("a handler")

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()

    def on_shutdown(self) -> None:
        ON.discard("a handler")


def uses_a_dispatcher(self: Handler, request: Request) -> None:
    with Dispatcher(Acme(), {}, RecordingStore()) as other:
        other.register(ModuleSpec("b", ModuleConfig, (Opens,)))
        other.dispatch("b.opens").raise_for_error()


def uses_a_temp_folder(self: Handler, request: Request) -> None:
    with own_temp(TEMPS, request):
        pass


def uses_another_level(self: Handler, request: Request) -> None:
    with self.context.at_level("personal"):
        pass


def writes_a_file(self: Handler, request: Request) -> None:
    with onto_disk(Staged()):
        pass


def runs_what_prints(self: Handler, request: Request) -> None:
    with scrubbed():
        pass


def finishes_what_may_be_slow(self: Handler, request: Request) -> None:
    with said_when_slow("a.job"):
        pass


def left_on(stdout: object) -> set[str]:
    """What is on though no call runs."""
    timers = [t for t in threading.enumerate() if isinstance(t, threading.Timer)]
    left = {
        "a folder that children share": TEMPS.dispatcher.own_temps,
        "a file": [f for f in OPENED if not f.closed],
        "the call's stdout": sys.stdout is not stdout,
        "a line to come": [t for t in timers if not t.finished.is_set()],
    }
    return ON | {name for name, there in left.items() if there}


@pytest.mark.parametrize(
    "uses",
    [
        uses_a_dispatcher,
        uses_a_temp_folder,
        uses_another_level,
        writes_a_file,
        runs_what_prints,
        finishes_what_may_be_slow,
    ],
)
def test_a_press_at_any_step_of_a_block_that_a_handler_enters_leaves_nothing_on(
    tenant: Acme, store: RecordingStore, uses: Callable[[Handler, Request], None]
):
    stdout = sys.stdout

    @pressed
    def handle(self: Handler, request: Request) -> Outcome:
        uses(self, request)
        return Outcome()

    ON.clear()
    with Dispatcher(tenant, {}, store, gateway=Gateway()) as d:
        d.register(ModuleSpec("tenant", ModuleConfig, (op("tenant.uses", on_handle=handle),)))
        d.dispatch("tenant.uses").raise_for_error()
        for got in pressed_at_each_step(lambda: d.dispatch("tenant.uses")):
            assert left_on(stdout) == set(), got.pressed
            OPENED.clear()
