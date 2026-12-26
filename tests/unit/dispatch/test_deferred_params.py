"""Every operation a job may have main run after it (`planner.defer`), for a call whose values are
the names of its params: main knows the write again as it planned it, and is sent no value. They
are read from the modules: a new operation or param is one of these without a line here."""

from __future__ import annotations

import dataclasses
import types
from collections.abc import Mapping
from enum import EnumType
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

import pytest

from toft.contracts import DeferredGrant, PlannedOutside, Status
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params, on_day, parse, required
from toft.core.scoped_paths import OutsidePath
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.grants import Grants
from toft.dispatch.planner import call_of
from toft.modules import MODULES

from .conftest import planned_outside

# a job runs one that is `child_in_runtime` itself
WRITES = {
    handler.name: handler
    for module in MODULES
    for handler in module.handlers
    if handler.runs_in == "main" and handler.safety_tier != "S0" and not handler.child_in_runtime
}

# of a param that takes no text of any other shape
EXAMPLES = {"features": ["db"], "python": "3.13"}


@dataclasses.dataclass(frozen=True, kw_only=True)
class GivenParams(Params):
    binds: Mapping[str, Any]


class Ask(Handler):
    """Asks for the write `asks`, as a job does."""

    name = "probe.ask"
    module = "probe"
    params_cls = GivenParams
    safety_tier = "S1"
    runs_in = "runtime"
    asks: tuple[str, dict[str, Any]] = ("", {})

    def on_handle(self, request: Request) -> Outcome:
        operation, params = type(self).asks
        self.context.dispatch(operation, **params)
        return Outcome()


def example(kind: Any, name: str) -> Any:
    """A value of the type `kind` with the letters of `name` wherever it holds a text."""
    of, args = get_origin(kind), get_args(kind)
    if of in (Union, types.UnionType):
        arms = [arm for arm in args if arm is not type(None)]
        return example(next((a for a in arms if is_mapping(a)), arms[0]), name)
    if of is Literal:
        return args[0]
    if isinstance(kind, EnumType):
        return next(iter(kind))
    if is_mapping(kind):
        return {f"{name} a": example(args[1], name), f"b {name}": example(args[1], name)}
    if of in (list, tuple):
        return [example(args[0], name)]
    if kind is OutsidePath:
        return str(toft_home().parent / name)
    if kind in (bool, int, float):
        return kind(1)
    assert kind in (str, Any), f"{kind}: say here what one looks like"
    return f"the {name} of it"


def is_mapping(kind: Any) -> bool:
    return isinstance(get_origin(kind), type) and issubclass(get_origin(kind), Mapping)


def given(params_cls: type[Params]) -> dict[str, Any]:
    """A param of each name, but those that go with no other one here (`sql` and `file`)."""
    hints = get_type_hints(params_cls)
    fields = sorted(dataclasses.fields(params_cls), key=required, reverse=True)
    params: dict[str, Any] = {}
    for f in fields:
        one = {f.name: EXAMPLES.get(f.name) or example(hints[f.name], f.name)}
        if required(f) or accepts(params_cls, {**params, **one}):
            params |= one
    return params


def outside(params: Mapping[str, Any]) -> tuple[PlannedOutside, ...]:
    """What main grants of the paths among `params`."""
    texts = [t for v in params.values() for t in (v if isinstance(v, list) else [v])]
    return tuple(
        planned_outside(Path(text))
        for text in texts
        if isinstance(text, str) and Path(text).is_absolute()
    )


def accepts(params_cls: type[Params], params: dict[str, Any]) -> bool:
    try:
        parse(params_cls, params, caller="probe")
    except HandlerError:
        return False
    return True


@pytest.mark.parametrize("operation", sorted(WRITES))
def test_a_value_that_is_a_param_s_name_changes_nothing_of_the_write(make_ticket, operation):
    write = WRITES[operation]
    names = [f.name for f in dataclasses.fields(write.params_cls)]
    params = given(write.params_cls)
    ticket = make_ticket(
        "probe.ask", {"binds": {str(n): v for n, v in enumerate(names)}}, outside=outside(params)
    )
    parsed = parse(write.params_cls, params, caller="probe")
    parsed, _ = on_day(parsed, ticket.planned_at.date())  # as the planner has it
    planned = call_of("probe", operation, parsed)
    ticket = dataclasses.replace(ticket, deferred=(DeferredGrant(planned),))
    Ask.asks = (operation, params)
    modules = (
        ModuleSpec("probe", ModuleConfig, (Ask,)),
        ModuleSpec(write.module, ModuleConfig, (write,)),
    )
    run = TicketRun(ticket, modules).result()
    assert run.outcome.status is Status.SUCCESS, run.outcome.errors
    (effect,) = run.effects
    assert list(effect.call.params) == list(planned.params)
    assert Grants.from_ticket(ticket).as_planned(effect).to_dict() == planned.to_dict()
    # and no value stands in what stands in them
    sent = str(list(effect.call.to_dict()["params"].values()))
    assert [name for name in names if f"the {name} of" in sent or f"{name} a" in sent] == []


def test_what_our_own_handlers_defer_is_among_them():
    assert {
        "artifacts.ensure",
        "artifacts.link",
        "artifacts.register",
        "storage.write_file",
        "storage.write_files",
    } <= WRITES.keys()
