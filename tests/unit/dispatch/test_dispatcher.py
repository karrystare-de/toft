"""The Dispatcher: params before the handler, the lifecycle, refusals, child dispatch, tiers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from toft.contracts import ErrorCategory, ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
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

MARKER = "hunter2-marker-secret"  # a secret: it must appear in no result, message or run
SEEN: list[Request] = []
EVENTS: list[str] = []


@dataclass(frozen=True, kw_only=True)
class EchoParams(Params):
    name: str
    count: int = 1
    token: str | None = field(default=None, metadata={"internal": True})


class Echo(Handler):
    """Echo the params back.

    Longer text that is not the one-line help.
    """

    name = "a.echo"
    module = "a"
    params_cls = EchoParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append(request)
        return Outcome(report={"name": request.params.name, "count": request.params.count})


class Counted(Handler):
    """Counts its lifecycle."""

    name = "a.counted"
    module = "a"
    safety_tier = "S0"

    def on_init(self, context: HandlerContext) -> None:
        EVENTS.append(f"init:{context.config.scope}")

    def on_handle(self, request: Request) -> Outcome:
        EVENTS.append("handle")
        return Outcome()

    def on_shutdown(self) -> None:
        EVENTS.append("shutdown")


class BadInit(Handler):
    """Fails half way through starting."""

    name = "a.badinit"
    module = "a"
    safety_tier = "S0"

    def on_init(self, context: HandlerContext) -> None:
        EVENTS.append("init")
        raise RuntimeError(f"cannot open password={MARKER}")

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - never reached
        EVENTS.append("handle")
        return Outcome()

    def on_shutdown(self) -> None:
        EVENTS.append("shutdown")


class RefusesInit(BadInit):
    """Refuses to start, saying why."""

    name = "a.refusesinit"

    def on_init(self, context: HandlerContext) -> None:
        EVENTS.append("init")
        raise HandlerError(ErrorCategory.UNSUPPORTED, "NO_DRIVER", "no driver", "Install it.")


class Boom(Handler):
    """Fails with an unexpected error."""

    name = "a.boom"
    module = "a"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        raise ValueError(f"password={MARKER} dsn=oracle://scott@db")


class NotAnOutcome(Handler):
    """Returns the wrong thing."""

    name = "a.wrong"
    module = "a"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return {"done": True}  # type: ignore[return-value]


class Silent(Handler):
    """Fails without saying why."""

    name = "a.silent"
    module = "a"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(status=Status.FAILED)


A = ModuleSpec("a", ModuleConfig, (Echo, Counted, BadInit, RefusesInit, Boom, NotAnOutcome, Silent))


class Store:
    """A run store that keeps what it is told."""

    def __init__(self, fail: bool = False) -> None:
        self.events: list[tuple] = []
        self.started_runs: list[dict] = []
        self.fail = fail

    def started(self, **run):
        if self.fail:
            raise OSError("disk full")
        self.started_runs.append(run)
        self.events.append(("started", run["run_id"], run["operation"]))

    def finished(self, result):
        self.events.append(("finished", result.run_id, result.status))

    def cancelled(self, run_id, reason):
        self.events.append(("cancelled", run_id, reason))


@dataclass(frozen=True)
class Acme:
    name: str = "acme"
    environment: str | None = None
    archived: bool = False


@pytest.fixture(autouse=True)
def _reset():
    SEEN.clear()
    EVENTS.clear()


def make(store=None, configs=None, tenant=Acme()) -> Dispatcher:
    d = Dispatcher(tenant, configs or {}, store or NullRunStore())
    d.register(A)
    return d


def err(res: ExecutionResult) -> Issue:
    assert res.status is Status.FAILED, res
    assert res.errors[0].hint, res.errors[0]  # QoL: every failure says how to fix it
    return res.errors[0]


def everything_said(res: ExecutionResult) -> str:
    return repr(res) + json.dumps(res.to_dict())


# -- params, then the handler -----------------------------------------------------------


def test_the_params_are_built_before_the_handler_runs():
    res = make().dispatch("a.echo", name="x", count=3)
    assert res.ok and dict(res.report) == {"name": "x", "count": 3}
    (req,) = SEEN
    assert isinstance(req.params, EchoParams) and req.params.count == 3
    assert (req.operation, req.run_id) == ("a.echo", res.run_id)
    assert len(res.run_id) == 26
    # the CLI's text is taken as the field's type
    assert make().dispatch("a.echo", from_cli=True, name="x", count="4").report["count"] == 4


def test_bad_params_fail_with_invalid_params_and_the_handler_never_runs():
    store = Store()
    d = make(store)
    e = err(d.dispatch("a.echo", name="x", cuont=2))
    assert e.code == "INVALID_PARAMS" and e.category is ErrorCategory.INVALID_INPUT
    assert "Did you mean `count`?" in e.hint
    assert err(d.dispatch("a.echo")).code == "INVALID_PARAMS"  # `name` is missing
    assert err(d.dispatch("a.echo", name=1)).code == "INVALID_PARAMS"
    assert err(d.dispatch("a.echo", name="x", token="t")).code == "INVALID_PARAMS"  # internal
    assert SEEN == [] and store.events == []  # refused before anything ran: not recorded


def test_a_top_level_call_cannot_forge_its_caller():
    d = make()
    for forged in ({"caller": "a"}, {"parent_run_id": "X"}):
        e = err(d.dispatch("a.echo", name="x", **forged))
        assert (
            e.code == "INVALID_PARAMS" and f"unknown parameter `{next(iter(forged))}`" in e.message
        )
    assert SEEN == []
    assert make().dispatch("a.echo", name="x").ok and SEEN[0].caller is None
    assert SEEN[0].parent_run_id is None


# -- the lifecycle ----------------------------------------------------------------------


def test_on_init_runs_once_before_the_first_call_and_on_shutdown_at_close():
    d = make(configs={"a": ModuleConfig(scope="s1")})
    for _ in range(3):
        assert d.dispatch("a.counted").ok
    assert EVENTS == ["init:s1", "handle", "handle", "handle"]
    assert d.close() == []
    assert d.close() == []  # idempotent
    assert EVENTS == ["init:s1", "handle", "handle", "handle", "shutdown"]
    e = err(d.dispatch("a.counted"))
    assert e.code == "DISPATCHER_CLOSED" and EVENTS[-1] == "shutdown"


def test_a_module_without_a_config_gets_its_defaults():
    with make() as d:
        d.dispatch("a.counted")
    assert EVENTS == ["init:None", "handle", "shutdown"]


def test_no_hook_runs_for_a_handler_never_called():
    d = make()
    d.close()
    assert EVENTS == []


def test_a_failed_init_is_handler_init_failed_and_still_shut_down_at_close():
    d = make()
    e = err(d.dispatch("a.badinit"))
    assert (e.code, e.category) == ("HANDLER_INIT_FAILED", ErrorCategory.INTERNAL)
    assert "RuntimeError" in e.message and "a.badinit" in e.message
    assert MARKER not in everything_said(d.dispatch("a.badinit"))
    assert EVENTS == ["init", "shutdown", "init"]  # a retry releases the failed attempt first
    assert d.close() == []
    assert EVENTS == ["init", "shutdown", "init", "shutdown"]


def test_an_init_that_refuses_keeps_its_own_error():
    d = make()
    e = err(d.dispatch("a.refusesinit"))
    assert (e.code, e.hint) == ("NO_DRIVER", "Install it.")
    d.close()
    assert EVENTS == ["init", "shutdown"]


def test_close_shuts_down_every_handler_newest_first_even_on_ctrl_c():
    class Interrupting(Handler):
        """Ctrl-C while shutting down."""

        name = "c.int"
        module = "c"
        safety_tier = "S0"

        def on_handle(self, request):
            return Outcome()

        def on_shutdown(self):
            EVENTS.append("interrupted")
            raise KeyboardInterrupt

    d = make()
    d.register(ModuleSpec("c", ModuleConfig, (Interrupting,)))
    d.dispatch("a.counted")
    d.dispatch("c.int")  # started last, shut down first
    with pytest.raises(KeyboardInterrupt):
        d.close()
    assert EVENTS[-2:] == ["interrupted", "shutdown"]


def test_a_failing_shutdown_is_reported_by_close():
    class Leaky(Handler):
        """Cannot let go."""

        name = "c.leaky"
        module = "c"
        safety_tier = "S0"

        def on_handle(self, request):
            return Outcome()

        def on_shutdown(self):
            raise OSError(f"locked by {MARKER}")

    d = make()
    d.register(ModuleSpec("c", ModuleConfig, (Leaky,)))
    d.dispatch("c.leaky")
    (problem,) = d.close()
    assert problem.code == "SHUTDOWN_FAILED" and "OSError" in problem.message
    assert problem.hint and MARKER not in repr(problem)


# -- refusals and bugs ------------------------------------------------------------------


def test_an_unknown_operation_suggests_the_closest():
    d = make()
    d.register(ModuleSpec("b", ModuleConfig, ()))
    e = err(d.dispatch("a.ecoh"))
    assert (e.code, e.category) == ("UNKNOWN_OPERATION", ErrorCategory.NOT_FOUND)
    assert e.hint.startswith("Did you mean `a.echo`?") and "Operations in `a`:" in e.hint
    e = err(d.dispatch("aa.echo"))
    assert "Did you mean `a.echo`?" in e.hint and "Modules: a, b." in e.hint
    e = err(d.dispatch("echo"))  # over the full names too
    assert "`a.echo`" in e.hint
    e = err(Dispatcher(Acme(), {}, NullRunStore()).dispatch("a.echo"))
    assert e.code == "UNKNOWN_OPERATION" and "(none registered)" in e.hint


def test_an_unexpected_exception_names_its_type_only():
    store = Store()
    res = make(store).dispatch("a.boom")
    e = err(res)
    assert (e.code, e.category) == ("UNEXPECTED_ERROR", ErrorCategory.INTERNAL)
    assert e.message == "ValueError in a.boom" and res.run_id in e.hint
    assert MARKER not in everything_said(res) and "oracle://" not in everything_said(res)
    assert MARKER not in repr(store.events)
    assert store.events[-1] == ("finished", res.run_id, Status.FAILED)


def test_a_handler_that_returns_no_outcome_is_a_bug():
    e = err(make().dispatch("a.wrong"))
    assert (e.code, e.message) == ("UNEXPECTED_ERROR", "TypeError in a.wrong")


def test_a_failure_without_an_error_gets_one():
    e = err(make().dispatch("a.silent"))
    assert (e.code, e.category) == ("FAILED_WITHOUT_ERROR", ErrorCategory.INTERNAL)


# -- run history ------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class LoginParams(Params):
    user: str
    password: str = field(default="", metadata={"secret": True})
    binds: dict = field(default_factory=dict)


class Login(Handler):
    """Logs in."""

    name = "c.login"
    module = "c"
    params_cls = LoginParams
    safety_tier = "S0"

    def on_handle(self, request):
        return Outcome(report={"user": request.params.user})


def test_the_run_store_gets_each_run_with_sanitized_params():
    store = Store()
    d = make(store, tenant=Acme(environment="dev"))
    d.register(ModuleSpec("c", ModuleConfig, (Login,)))
    res = d.dispatch("c.login", user="scott", password=MARKER, binds={"id": MARKER})
    assert res.ok
    (run,) = store.started_runs
    assert run["params"] == {"user": "scott", "password": "<redacted>", "binds": "<redacted>"}
    assert (run["run_id"], run["operation"], run["module"], run["safety_tier"]) == (
        res.run_id,
        "c.login",
        "c",
        "S0",
    )
    assert (run["environment"], run["caller"], run["parent_run_id"]) == ("dev", None, None)
    assert store.events[-1] == ("finished", res.run_id, Status.SUCCESS)
    assert MARKER not in repr(store.started_runs)


def test_a_failing_run_store_never_fails_the_run_and_says_so():
    res = make(Store(fail=True)).dispatch("a.echo", name="x")
    assert res.ok
    (note,) = res.warnings
    assert note.code == "RUN_NOT_RECORDED" and "OSError" in note.message
    assert "toft doctor" in note.hint


def test_a_busy_run_history_says_another_process_holds_it():
    class Busy(Store):
        def started(self, **run):
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "busy", "wait")

    (note,) = make(Busy()).dispatch("a.echo", name="x").warnings
    assert "CATALOG_BUSY" in note.message and "Another toft process" in note.hint


def test_finishing_a_run_is_tried_twice():
    class Flaky(Store):
        def finished(self, result):
            if self.events[-1][0] != "retry":
                self.events.append(("retry",))
                raise OSError("blip")
            super().finished(result)

    store = Flaky()
    res = make(store).dispatch("a.echo", name="x")
    assert not res.warnings and store.events[-1] == ("finished", res.run_id, Status.SUCCESS)


def test_a_call_stopped_with_ctrl_c_is_recorded_as_cancelled():
    class Stop(Handler):
        """Interrupted."""

        name = "c.stop"
        module = "c"
        safety_tier = "S0"

        def on_handle(self, request):
            raise KeyboardInterrupt

    store = Store()
    d = make(store)
    d.register(ModuleSpec("c", ModuleConfig, (Stop,)))
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("c.stop")
    assert store.events[-1][0] == "cancelled" and store.events[-1][2] == "KeyboardInterrupt"
