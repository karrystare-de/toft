"""`value_required`: an operation whose data comes only as the call's value (dataset.write's
rows). A top-level call with no value is refused once its params parse and before it plans or
runs, with no run recorded; a module's own child call reaches the handler, which decides."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.contracts import ErrorCategory, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
    value_required_error,
)

HINT = "Pass the rows as the value: s.sink.take('a', value=table)."
SEEN: list[object] = []


@dataclass(frozen=True, kw_only=True)
class TakeParams(Params):
    name: str = field(metadata={"help": "Where the rows go."})


class Take(Handler):
    """Take rows."""

    name = "sink.take"
    module = "sink"
    params_cls = TakeParams
    safety_tier = "S1"
    value_required = HINT
    needs_tenant = False  # a Dispatcher with no tenant runs it

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append(request.value)
        return Outcome(report={"name": request.params.name, "had": request.value is not None})


class Relay(Handler):
    """Call sink.take as a child, with no value."""

    name = "boss.relay"
    module = "boss"
    safety_tier = "S0"
    needs_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("sink.take", name="b")
        return Outcome(report=dict(res.report))


def dispatcher() -> Dispatcher:
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("sink", ModuleConfig, (Take,)))
    d.register(ModuleSpec("boss", ModuleConfig, (Relay,)))
    return d


def test_a_top_level_call_with_no_value_is_refused_before_the_handler_runs():
    SEEN.clear()
    d = dispatcher()
    res = d.dispatch("sink.take", name="a")
    assert res.status is Status.FAILED
    (e,) = res.errors
    assert (e.code, e.category) == ("VALUE_REQUIRED", ErrorCategory.INVALID_INPUT)
    assert e.message == "sink.take needs a value, and none was given" and e.hint == HINT
    assert SEEN == []
    assert d.dispatch("sink.take", [1, 2], name="a").report == {"name": "a", "had": True}
    # params first: a call that could never run says what is wrong with them
    assert d.dispatch("sink.take").errors[0].code == "INVALID_PARAMS"


def test_a_child_call_reaches_the_handler():
    SEEN.clear()
    assert dispatcher().dispatch("boss.relay").report == {"name": "b", "had": False}
    assert SEEN == [None]


def test_the_operation_says_it_needs_a_value():
    ops = {o.name: o for o in dispatcher().operations()}
    assert ops["sink.take"].value_required == HINT
    assert ops["boss.relay"].value_required is None
    made = value_required_error("sink.take", HINT)
    assert (made.code, made.hint) == ("VALUE_REQUIRED", HINT)
