"""Routing: a `runs_in="runtime"` operation goes to the executor, never to its handler; and
the registered modules as `dispatcher.modules()` gives them."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType

import pytest

from toft.contracts import ErrorCategory, Status
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerError,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
    RuntimeCall,
)

MARKER = "hunter2-marker-secret"


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    text: str
    password: str = field(default="", metadata={"secret": True})


class Say(Handler):
    """Say the text back, in a runtime."""

    name = "r.say"
    module = "r"
    params_cls = SayParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in a runtime
        raise AssertionError("a runtime operation ran in main")


class Relay(Handler):
    """Asks the runtime operation, as a child."""

    name = "m.relay"
    module = "m"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        said = self.context.dispatch("r.say", text="from main")
        return Outcome(report={"said": said.report["ran"]})


@dataclass(frozen=True, kw_only=True)
class RConfig(ModuleConfig):
    retries: int = 0


R = ModuleSpec("r", RConfig, (Say,))
M = ModuleSpec("m", ModuleConfig, (Relay,))


class FakeExecutor:
    def __init__(self, context) -> None:
        self.context = context
        self.calls: list[RuntimeCall] = []
        self.closed = False

    def execute(self, call: RuntimeCall) -> Outcome:
        self.calls.append(call)
        if call.request.params.text == "refuse":
            raise HandlerError(ErrorCategory.EXTERNAL, "RUNTIME_DOWN", "no runtime", "Start it.")
        if call.request.params.text == "crash":
            raise OSError(f"broken pipe to {MARKER}")
        return Outcome(report={"ran": call.request.operation}, value=call.request.value)

    def close(self) -> None:
        self.closed = True


class Store:
    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.params: list[dict] = []

    def started(self, **run):
        self.events.append(("started", run["operation"], run["caller"]))
        self.params.append(run["params"])

    def finished(self, result):
        self.events.append(("finished", result.operation, result.status))

    def cancelled(self, run_id, reason):
        self.events.append(("cancelled", run_id))


@dataclass(frozen=True)
class Acme:
    name: str = "acme"
    environment: str | None = None
    archived: bool = False


def with_executor(store=None, configs=None) -> tuple[Dispatcher, list[FakeExecutor]]:
    made: list[FakeExecutor] = []

    def provide(context) -> FakeExecutor:
        made.append(FakeExecutor(context))
        return made[-1]

    d = Dispatcher(Acme(), configs or {}, store or NullRunStore())
    d.register(R)
    d.register(M)
    d.register(ModuleSpec("exec", ModuleConfig, (), executor=provide))
    return d, made


def test_a_runtime_operation_without_an_executor_is_no_executor():
    store = Store()
    d = Dispatcher(Acme(), {}, store)
    d.register(R)
    res = d.dispatch("r.say", text="hi")
    assert res.status is Status.FAILED
    (e,) = res.errors
    assert (e.code, e.category) == ("NO_EXECUTOR", ErrorCategory.UNSUPPORTED)
    assert "r.say" in e.message and "toft.init()" in e.hint
    assert store.events == []  # refused before anything ran: not recorded


def test_a_runtime_operation_is_parsed_recorded_and_handed_to_the_executor():
    store = Store()
    cfg = RConfig(retries=2)
    d, made = with_executor(store, {"r": cfg})
    res = d.dispatch("r.say", "a value", text="hi", password=MARKER)
    assert res.ok and dict(res.report) == {"ran": "r.say"} and res.value == "a value"
    (ex,) = made
    (call,) = ex.calls
    assert call.handler is Say and call.configs["r"] is cfg
    assert isinstance(call.request.params, SayParams) and call.request.params.text == "hi"
    assert (call.request.run_id, call.request.caller) == (res.run_id, None)
    assert ex.context.module == "exec"  # the executor is built from its own module's context
    assert store.events == [("started", "r.say", None), ("finished", "r.say", Status.SUCCESS)]
    assert store.params == [{"text": "hi", "password": "<redacted>"}]
    assert d.dispatch("r.say", text="again").ok
    assert len(made) == 1  # one executor per Dispatcher
    assert d.close() == [] and ex.closed


def test_bad_params_for_a_runtime_operation_never_reach_the_executor():
    d, made = with_executor()
    res = d.dispatch("r.say", txt="hi")
    assert res.errors[0].code == "INVALID_PARAMS" and "Did you mean `text`?" in res.errors[0].hint
    assert made == []  # not even built


def test_a_child_runtime_operation_goes_to_the_executor_with_its_caller():
    store = Store()
    d, made = with_executor(store)
    res = d.dispatch("m.relay")
    assert res.ok and res.report["said"] == "r.say"
    (call,) = made[0].calls
    assert call.request.caller == "m" and call.request.parent_run_id == res.run_id
    assert [e[:3] for e in store.events[:2]] == [
        ("started", "m.relay", None),
        ("started", "r.say", "m"),
    ]


def test_what_the_executor_raises_fails_the_call_safely():
    d, _ = with_executor()
    (e,) = d.dispatch("r.say", text="refuse").errors
    assert (e.code, e.hint) == ("RUNTIME_DOWN", "Start it.")
    res = d.dispatch("r.say", text="crash")
    (e,) = res.errors
    assert (e.code, e.message) == ("UNEXPECTED_ERROR", "OSError in r.say")
    assert MARKER not in repr(res) + str(res.to_dict())


def test_an_executor_that_fails_to_close_is_reported():
    class Stuck(FakeExecutor):
        def close(self):
            raise OSError("stuck")

    d = Dispatcher(Acme(), {}, NullRunStore())
    d.register(R)
    d.register(ModuleSpec("exec", ModuleConfig, (), executor=Stuck))
    assert d.dispatch("r.say", text="hi").ok
    (problem,) = d.close()
    assert problem.code == "SHUTDOWN_FAILED" and "executor" in problem.message and problem.hint


def test_a_second_module_with_an_executor_is_refused():
    d, _ = with_executor()
    with pytest.raises(HandlerError) as e:
        d.register(ModuleSpec("other", ModuleConfig, (), executor=FakeExecutor))
    assert e.value.code == "EXECUTOR_EXISTS" and "`exec`" in e.value.hint
    assert d.executor_module() == "exec"


# -- the registered modules -------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PgConnector(ConnectorConfig):
    port: int = 5432


def test_modules_gives_every_registered_spec_with_what_other_modules_read():
    def store_for(tenant):
        return NullRunStore()

    notebook = ModuleSpec("notebook", ModuleConfig, (), owns_scope=True, scope="notebooks")
    db = ModuleSpec(
        "db",
        ModuleConfig,
        (),
        artifact_types=("query",),
        connector_configs={"postgres": PgConnector},
    )
    runs = ModuleSpec("runs", ModuleConfig, (), run_store=store_for)
    d, _ = with_executor()
    for spec in (notebook, db, runs):
        d.register(spec)
    specs = {m.name: m for m in d.modules()}
    assert list(specs) == ["r", "m", "exec", "notebook", "db", "runs"]
    assert (specs["notebook"].owns_scope, specs["notebook"].scope) == (True, "notebooks")
    assert (specs["db"].owns_scope, specs["db"].scope) == (False, "db")  # its name unless set
    assert specs["db"].artifact_types == ("query",)
    assert specs["db"].connector_configs == {"postgres": PgConnector}
    assert isinstance(specs["db"].connector_configs, MappingProxyType)  # read-only
    assert specs["runs"].run_store is store_for and specs["runs"].executor is None
    assert specs["exec"].executor is not None and specs["r"].run_store is None
