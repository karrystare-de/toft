"""A Dispatcher and its registry (`_registry.py`; `test_registry.py` has that one by itself): the
one lock they share, as its calls in progress do too (`_frames.py`), and what the Dispatcher says
before it asks. Its open cursors (`_cursors.py`) have a lock of their own."""

from __future__ import annotations

import threading
from collections.abc import Callable

import pytest

from toft.contracts import Call
from toft.core.config import ModuleConfig
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    HandlerError,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
)
from toft.dispatch._ticketrun import TicketRun

ASKS: dict[str, Callable[[Dispatcher, HandlerContext], object]] = {
    "register": lambda d, c: d.register(ModuleSpec("b", ModuleConfig, ())),
    "modules": lambda d, c: d.modules(),
    "operations": lambda d, c: d.operations(),
    "executor_module": lambda d, c: d.executor_module(),
    "handler_for": lambda d, c: d.handler_for("a.start"),
    "mark_secret": lambda d, c: d.mark_secret(c, "met"),
}


@pytest.mark.parametrize("asked", ASKS)
def test_another_thread_waits_while_a_handler_starts(asked):
    """The Dispatcher holds its lock as long as `on_init` runs. Had one of its parts one of its own,
    one thread could hold the first and wait for the second while another does the opposite."""
    asking: list[threading.Thread] = []

    class Start(Handler):
        """Starts while another thread asks."""

        name = "a.start"
        module = "a"
        safety_tier = "S0"
        needs_tenant = False

        def on_init(self, context) -> None:
            given = (context.dispatcher, context)
            thread = threading.Thread(target=ASKS[asked], args=given, daemon=True)
            thread.start()
            thread.join(0.2)  # with a lock of its own it would have its answer in far less
            asking.append(thread)
            assert thread.is_alive()

        def on_handle(self, request: Request) -> Outcome:
            return Outcome()

    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(ModuleSpec("a", ModuleConfig, (Start,)))
        d.dispatch("a.start").raise_for_error()
        asking[0].join(60)
        assert not asking[0].is_alive()  # it has it once the handler has started


OF_A_CURSOR: dict[str, Callable[[Dispatcher], object]] = {
    "has_cursor": lambda d: d.has_cursor("C"),
    "next_batch": lambda d: d.next_batch("C"),
    "close_cursor": lambda d: d.close_cursor("C"),
    "release_cursor": lambda d: d.release_cursor("C"),
    "close_released": lambda d: d.close_released(),
}


@pytest.mark.parametrize("asked", OF_A_CURSOR)
def test_no_question_of_a_cursor_waits_while_a_handler_starts(asked):
    """A session asks each of its Dispatchers, so the other level would wait too."""
    answered: list[bool] = []

    class Start(Handler):
        """Starts while another thread asks."""

        name = "a.start"
        module = "a"
        safety_tier = "S0"
        needs_tenant = False

        def on_init(self, context) -> None:
            asks = (context.dispatcher,)
            thread = threading.Thread(target=OF_A_CURSOR[asked], args=asks, daemon=True)
            thread.start()
            thread.join(20)
            answered.append(not thread.is_alive())

        def on_handle(self, request: Request) -> Outcome:
            return Outcome()

    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(ModuleSpec("a", ModuleConfig, (Start,)))
        d.dispatch("a.start").raise_for_error()
    assert answered == [True]


class Parent(Handler):
    """Runs a child of another module."""

    name = "b.parent"
    module = "b"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=dict(self.context.dispatch("c.child").report))


class Child(Handler):
    """Asks for an operation that no plan named."""

    name = "c.child"
    module = "c"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        (error,) = self.context.dispatch("d.none", check=False).errors
        return Outcome(report={"code": error.code, "hint": error.hint})


@pytest.mark.parametrize("name", ["b.parent", "b.praent"])
def test_a_closed_one_says_that_it_is_closed(name):
    """Of an operation that it had, and of one that it never had."""
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(ModuleSpec("b", ModuleConfig, (Parent,)))
    with pytest.raises(HandlerError) as refused:
        d.operation(name)
    assert refused.value.code == "DISPATCHER_CLOSED"


def test_in_a_runtime_the_module_that_asked_is_the_one_whose_plan_lacks_it(make_ticket):
    """The ticket is of `b`; `c` asked for what is not there."""
    ticket = make_ticket("b.parent", children=(Call("b", "c.child", {}),))
    modules = tuple(ModuleSpec(h.module, ModuleConfig, (h,)) for h in (Parent, Child))
    told = TicketRun(ticket, modules).result().outcome.report
    assert told["code"] == "NOT_GRANTED" and "in `c`'s plan()" in told["hint"]
