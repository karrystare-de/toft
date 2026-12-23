"""`LateParams`: an operation whose params are read from somewhere slow (a kit's script) is
registered, listed and stood in for without reading them; they are read when the operation is
described, planned or run, and only then held to the rules every handler's params keep."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Dispatcher, Handler, LateParams, ModuleSpec, NullRunStore, Outcome
from toft.testing import inline_session, ok


@dataclass(frozen=True, kw_only=True)
class PaintParams(Params):
    colour: str = "red"
    dry_run: bool = False


@dataclass(frozen=True, kw_only=True)
class ReservedParams(Params):
    json: str = ""


class Script:
    """Where a late operation's params are: it counts how often they are read."""

    def __init__(self, given) -> None:
        self.given, self.reads = given, 0

    def read(self) -> type[Params]:
        self.reads += 1
        if isinstance(self.given, Exception):
            raise self.given
        return self.given


def late(script: Script, **attrs) -> type[Handler]:
    def on_handle(self, request):
        return Outcome(report={"colour": request.params.colour})

    given = {
        "__doc__": "Paint.",
        "name": "kits.paint",
        "module": "kits",
        "safety_tier": "S0",
        "needs_tenant": False,
        "params_cls": LateParams(script.read),
        "on_handle": on_handle,
        **attrs,
    }
    return type("Paint", (Handler,), given)


def registered(*handlers: type[Handler]) -> Dispatcher:
    dispatcher = Dispatcher(None, {}, NullRunStore())
    dispatcher.register(ModuleSpec("kits", ModuleConfig, handlers))
    return dispatcher


def test_registering_and_listing_a_late_operation_reads_no_params():
    script = Script(PaintParams)
    (info,) = registered(late(script)).operations()

    assert (info.name, info.help, info.safety_tier, info.runs_in) == (
        "kits.paint",
        "Paint.",
        "S0",
        "main",
    )
    assert info.late and script.reads == 0


def test_its_params_are_read_once_when_first_described_or_run():
    script = Script(PaintParams)
    dispatcher = registered(late(script))
    (info,) = dispatcher.operations()

    assert info.params_cls is PaintParams and info.dry_run is True
    done = dispatcher.dispatch("kits.paint", colour="blue")
    assert done.report["colour"] == "blue" and script.reads == 1


def test_an_operation_with_params_of_its_own_is_not_late():
    (info,) = registered(late(Script(None), params_cls=PaintParams)).operations()
    assert not info.late and info.params_cls is PaintParams


def test_params_that_cannot_be_read_fail_the_call_and_are_read_again_the_next_time():
    broken = HandlerError(ErrorCategory.UNSUPPORTED, "KIT_NOT_READY", "no interface", "Run it.")
    script = Script(broken)
    dispatcher = registered(late(script))

    failed = dispatcher.dispatch("kits.paint", colour="blue")
    assert failed.status is Status.FAILED and failed.errors[0].code == "KIT_NOT_READY"

    script.given = PaintParams  # the script is put right
    assert dispatcher.dispatch("kits.paint").report["colour"] == "red"


def test_late_params_keep_the_names_dispatch_and_the_cli_reserve():
    """Every other handler's are refused when it registers; a late one's when they are read,
    so one bad script breaks its own operation only."""
    dispatcher = registered(late(Script(ReservedParams)))

    failed = dispatcher.dispatch("kits.paint")
    assert failed.errors[0].code == "PARAM_NAME_RESERVED"
    with pytest.raises(HandlerError, match="kits.paint has a param `json`"):
        _ = dispatcher.operations()[0].params_cls


def test_a_runtime_that_loads_the_module_reads_no_late_params(tmp_path):
    """A job of one kit loads the module of them all: the others stay unread."""
    main_kit, runtime_kit = Script(PaintParams), Script(PaintParams)
    paint = late(main_kit, needs_tenant=True)
    spray = late(runtime_kit, name="kits.spray", runs_in="runtime", needs_tenant=True)
    with inline_session(modules=(ModuleSpec("kits", ModuleConfig, (paint, spray)),)) as s:
        done = ok(s.dispatch("kits.spray", colour="green"))

    assert done.report["colour"] == "green"
    assert (main_kit.reads, runtime_kit.reads) == (0, 1)
