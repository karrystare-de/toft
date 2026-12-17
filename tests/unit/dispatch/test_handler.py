"""The handler lifecycle: each hook runs once, in order, and only through the state machine."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from toft.core.config import ModuleConfig
from toft.dispatch import (
    Handler,
    HandlerContext,
    HandlerState,
    HandlerStateError,
    Outcome,
    Request,
)
from toft.dispatch.dispatcher import Dispatcher, NullRunStore


class Tracked(Handler):
    """Records each hook it runs."""

    name = "a.tracked"
    module = "a"
    safety_tier = "S0"

    def __init__(self) -> None:
        super().__init__()
        self.events: list[str] = []

    def on_init(self, context: HandlerContext) -> None:
        self.events.append("init")

    def on_handle(self, request: Request) -> Outcome:
        self.events.append("handle")
        return Outcome()

    def on_shutdown(self) -> None:
        self.events.append("shutdown")


class FailsToStart(Tracked):
    """Fails half way through on_init."""

    def on_init(self, context: HandlerContext) -> None:
        self.events.append("init")
        raise RuntimeError("half started")


@dataclass(frozen=True)
class Acme:
    name: str = "acme"
    environment: str | None = None
    archived: bool = False


def context() -> HandlerContext:
    return HandlerContext(Acme(), ModuleConfig(), "a", Dispatcher(Acme(), {}, NullRunStore()))


def request() -> Request:
    return Request(run_id="r1", operation="a.tracked", params=Tracked.params_cls())


def test_a_handler_runs_in_main_unless_it_says_runtime():
    assert Handler.runs_in == "main" and Tracked.runs_in == "main"
    assert (Handler.hidden, Handler.child_only) == (False, False)


def test_each_hook_runs_once_in_order():
    h = Tracked()
    assert h.state is HandlerState.CREATED
    h.init(context())
    assert h.state is HandlerState.READY and h.context.module == "a"
    h.handle(request())
    h.handle(request())
    h.shutdown()
    h.shutdown()  # idempotent
    assert h.events == ["init", "handle", "handle", "shutdown"]
    assert h.state is HandlerState.STOPPED


def test_a_hook_out_of_order_is_refused():
    h = Tracked()
    with pytest.raises(HandlerStateError, match="cannot handle while created"):
        h.handle(request())
    with pytest.raises(HandlerStateError, match="only available after init"):
        h.context  # noqa: B018
    h.init(context())
    with pytest.raises(HandlerStateError, match="cannot init while ready"):
        h.init(context())
    h.shutdown()
    with pytest.raises(HandlerStateError, match="cannot handle while stopped"):
        h.handle(request())
    assert h.events == ["init", "shutdown"]


def test_shutdown_runs_after_a_failed_init_and_never_without_one():
    h = FailsToStart()
    with pytest.raises(RuntimeError):
        h.init(context())
    assert h.state is HandlerState.FAILED
    with pytest.raises(HandlerStateError):
        h.handle(request())
    h.shutdown()
    assert h.events == ["init", "shutdown"]

    never = Tracked()
    never.shutdown()  # on_init never ran: nothing to release
    assert never.events == [] and never.state is HandlerState.STOPPED
