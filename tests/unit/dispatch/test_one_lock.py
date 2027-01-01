"""One lock for all of a Dispatcher: a part of it that stands in a file of its own (`_registry.py`)
is given that lock. With two, one thread could hold the first and wait for the second while
another does the opposite."""

from __future__ import annotations

import threading
from collections.abc import Callable

import pytest

from toft.core.config import ModuleConfig
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request

ASKS: dict[str, Callable[[Dispatcher], object]] = {
    "register": lambda d: d.register(ModuleSpec("b", ModuleConfig, ())),
    "modules": lambda d: d.modules(),
    "operations": lambda d: d.operations(),
    "executor_module": lambda d: d.executor_module(),
    "handler_for": lambda d: d.handler_for("a.start"),
}


@pytest.mark.parametrize("asked", ASKS)
def test_another_thread_waits_while_a_handler_starts(asked):
    """The Dispatcher holds its lock as long as `on_init` runs."""
    asking: list[threading.Thread] = []

    class Start(Handler):
        """Starts while another thread asks."""

        name = "a.start"
        module = "a"
        safety_tier = "S0"
        needs_tenant = False

        def on_init(self, context) -> None:
            thread = threading.Thread(target=ASKS[asked], args=(context.dispatcher,), daemon=True)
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
