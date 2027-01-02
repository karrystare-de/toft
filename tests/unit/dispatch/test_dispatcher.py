"""The Dispatcher: params before the handler, the lifecycle, refusals, child dispatch, tiers."""

from __future__ import annotations

import errno
import gc
import itertools
import json
import os
import re
import threading
import weakref
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ErrorCategory, ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.params import MAX_NESTING, Params
from toft.core.paths import LONG_PATHS_HINT
from toft.core.tenant import toft_home
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    HandlerError,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
    RunStart,
    Tenant,
    cancelled_run,
    refuse_changes,
    runs_told,
)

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


@dataclass(frozen=True, kw_only=True)
class AConfig(ModuleConfig):
    dsn: str = ""


class BadInit(Handler):
    """Fails half way through starting, saying more than it should."""

    name = "a.badinit"
    module = "a"
    safety_tier = "S0"

    def on_init(self, context: HandlerContext) -> None:
        EVENTS.append("init")
        raise RuntimeError(f"cannot open {context.config.dsn}")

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


@dataclass(frozen=True, kw_only=True)
class BoomParams(Params):
    dsn: str = field(default="", metadata={"secret": True})


class Boom(Handler):
    """Fails with an unexpected error, whose message holds what it was given."""

    name = "a.boom"
    module = "a"
    params_cls = BoomParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        raise ValueError(f"cannot connect to {request.params.dsn}")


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


@dataclass(frozen=True, kw_only=True)
class AboutParams(Params):
    name: str
    title: str | None = None  # of the call that this one makes


class About(Handler):
    """Refuses one of its params, or has another call of its own refuse one."""

    name = "a.about"
    module = "a"
    params_cls = AboutParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        if request.params.title is not None:
            self.context.dispatch("a.about", name=request.params.title)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT, "NO", "no", "Do.", param=request.params.name
        )


A = ModuleSpec(
    "a", AConfig, (Echo, Counted, BadInit, RefusesInit, Boom, NotAnOutcome, Silent, About)
)


@pytest.fixture(autouse=True)
def _reset():
    SEEN.clear()
    EVENTS.clear()
    CAUGHT.clear()


def make(tenant: Tenant, store=None, configs=None) -> Dispatcher:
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


def test_the_params_are_built_before_the_handler_runs(tenant):
    res = make(tenant).dispatch("a.echo", name="x", count=3)
    assert res.ok and dict(res.report) == {"name": "x", "count": 3}
    (req,) = SEEN
    assert isinstance(req.params, EchoParams) and req.params.count == 3
    assert (req.operation, req.run_id) == ("a.echo", res.run_id)
    assert len(res.run_id) == 26
    # the CLI's text is taken as the field's type
    assert make(tenant).dispatch("a.echo", from_cli=True, name="x", count="4").report["count"] == 4


def test_bad_params_fail_with_invalid_params_and_the_handler_never_runs(tenant, store):
    d = make(tenant, store)
    e = err(d.dispatch("a.echo", name="x", cuont=2))
    assert e.code == "INVALID_PARAMS" and e.category is ErrorCategory.INVALID_INPUT
    assert "Did you mean `count`?" in e.hint
    assert err(d.dispatch("a.echo")).code == "INVALID_PARAMS"  # `name` is missing
    assert err(d.dispatch("a.echo", name=1)).code == "INVALID_PARAMS"
    assert err(d.dispatch("a.echo", name="x", token="t")).code == "INVALID_PARAMS"  # internal
    assert SEEN == [] and store.events == []  # refused before anything ran: not recorded


def test_an_error_names_a_param_of_the_call_or_none(tenant):
    """What a part of the call says of a param of its own may be none of the call's."""
    d = make(tenant)
    assert err(d.dispatch("a.about", name="title")).param == "title"
    assert err(d.dispatch("a.about", name="due")).param is None
    assert err(d.dispatch("a.about", name="name", title="due")).param is None
    assert err(d.dispatch("a.about", name="due", title="name")).param == "name"


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    data: list[Any] = field(default_factory=list)
    key: list[Any] = field(default_factory=list, metadata={"secret": True})
    child: bool = False


class Keep(Handler):
    """Keeps what it is given; with `child`, gives its `data` in a list to itself as a child
    call, one level deeper."""

    name = "k.keep"
    module = "k"
    params_cls = KeepParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        if request.params.child:
            res = self.context.dispatch("k.keep", check=False, data=[request.params.data])
            return Outcome(report={"child": res.errors[0].message if res.errors else ""})
        SEEN.append(request)
        return Outcome()


def _nested(levels: int) -> list[Any]:
    """`levels` lists, each inside the next: `[[]]` is 2."""
    value: list[Any] = []
    for _ in range(levels - 1):
        value = [value]
    return value


@pytest.mark.parametrize("name", ["data", "key"])  # a plain field, and a secret one
def test_a_value_nested_5000_deep_is_invalid_params_never_raised(tenant, store, name):
    """The walk that finds a call's secrets ran before any check, and Python stops it about
    1000 levels down: a value 5000 deep raised RecursionError out of the Dispatcher. Any value
    nested deeper than MAX_NESTING is refused while its params are built, before anything
    walks it, with one message and hint, from a child call too."""
    d = make(tenant, store)
    d.register(ModuleSpec("k", ModuleConfig, (Keep,)))
    refused = [err(d.dispatch("k.keep", **{name: _nested(n)})) for n in (5000, MAX_NESTING + 1)]
    assert {(e.code, e.message, e.hint) for e in refused} == {
        (
            "INVALID_PARAMS",
            f"KeepParams: `{name}`: lists or mappings nested deeper than {MAX_NESTING}",
            refused[0].hint,
        )
    }
    assert SEEN == [] and store.events == []  # refused before anything ran: not recorded
    assert d.dispatch("k.keep", **{name: _nested(MAX_NESTING)}).ok and len(SEEN) == 1
    res = d.dispatch("k.keep", child=True, data=_nested(MAX_NESTING))  # one deeper in the child
    deeper = f"KeepParams: `data`: lists or mappings nested deeper than {MAX_NESTING}"
    assert res.ok and res.report["child"] == deeper and len(SEEN) == 1


def test_a_top_level_call_cannot_forge_its_caller(tenant):
    d = make(tenant)
    for forged in ({"caller": "a"}, {"parent_run_id": "X"}):
        e = err(d.dispatch("a.echo", name="x", **forged))
        assert (
            e.code == "INVALID_PARAMS" and f"unknown parameter `{next(iter(forged))}`" in e.message
        )
    assert SEEN == []
    assert make(tenant).dispatch("a.echo", name="x").ok and SEEN[0].caller is None
    assert SEEN[0].parent_run_id is None


# -- the lifecycle ----------------------------------------------------------------------


def test_on_init_runs_once_before_the_first_call_and_on_shutdown_at_close(tenant):
    d = make(tenant, configs={"a": AConfig(scope="s1")})
    for _ in range(3):
        assert d.dispatch("a.counted").ok
    assert EVENTS == ["init:s1", "handle", "handle", "handle"]
    assert d.close() == []
    assert d.close() == []  # idempotent
    assert EVENTS == ["init:s1", "handle", "handle", "handle", "shutdown"]
    e = err(d.dispatch("a.counted"))
    assert e.code == "DISPATCHER_CLOSED" and EVENTS[-1] == "shutdown"


def test_a_module_without_a_config_gets_its_defaults(tenant):
    with make(tenant) as d:
        d.dispatch("a.counted")
    assert EVENTS == ["init:None", "handle", "shutdown"]


def test_no_hook_runs_for_a_handler_never_called(tenant):
    d = make(tenant)
    d.close()
    assert EVENTS == []


def test_a_failed_init_is_handler_init_failed_and_still_shut_down_at_close(tenant, marker):
    d = make(tenant, configs={"a": AConfig(dsn=f"oracle://scott:{marker}@db")})
    res = d.dispatch("a.badinit")
    e = err(res)
    assert (e.code, e.category) == ("HANDLER_INIT_FAILED", ErrorCategory.INTERNAL)
    assert "RuntimeError" in e.message and "a.badinit" in e.message
    assert marker not in everything_said(res)
    assert marker not in everything_said(d.dispatch("a.badinit"))
    assert EVENTS == ["init", "shutdown", "init"]  # a retry releases the failed attempt first
    assert d.close() == []
    assert EVENTS == ["init", "shutdown", "init", "shutdown"]


def test_an_init_that_refuses_keeps_its_own_error(tenant):
    d = make(tenant)
    e = err(d.dispatch("a.refusesinit"))
    assert (e.code, e.hint) == ("NO_DRIVER", "Install it.")
    d.close()
    assert EVENTS == ["init", "shutdown"]


def test_close_shuts_down_every_handler_newest_first_even_on_ctrl_c(tenant):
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

    d = make(tenant)
    d.register(ModuleSpec("c", ModuleConfig, (Interrupting,)))
    d.dispatch("a.counted")
    d.dispatch("c.int")  # started last, shut down first
    with pytest.raises(KeyboardInterrupt):
        d.close()
    assert EVENTS[-2:] == ["interrupted", "shutdown"]


def test_a_failing_shutdown_before_a_retry_is_a_warning_on_that_call(tenant, marker):
    class Flaky(Handler):
        """Starts on the second try, and cannot let go of the first."""

        name = "c.flaky"
        module = "c"
        safety_tier = "S0"
        tries = 0

        def on_init(self, context):
            type(self).tries += 1
            if type(self).tries == 1:
                raise RuntimeError("not yet")

        def on_handle(self, request):
            return Outcome()

        def on_shutdown(self):
            raise OSError(f"locked by {marker}")

    d = make(tenant)
    d.register(ModuleSpec("c", ModuleConfig, (Flaky,)))
    assert err(d.dispatch("c.flaky")).code == "HANDLER_INIT_FAILED"
    res = d.dispatch("c.flaky")  # shuts the failed one down first, then starts again
    assert res.ok
    (warning,) = res.warnings
    assert warning.code == "SHUTDOWN_FAILED" and "OSError" in warning.message
    assert "c.flaky" in warning.message and warning.hint
    assert marker not in everything_said(res)


def test_a_closed_dispatcher_leaves_memory_with_who_held_it(tenant):
    """At once, not when the garbage collector comes by: nothing of its own leads back to it."""
    d = Dispatcher(tenant, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Echo,)))
    d.dispatch("a.echo", name="x").raise_for_error()
    d.close()
    gone = weakref.ref(d)
    gc.disable()
    try:
        del d
        assert gone() is None
    finally:
        gc.enable()


def test_a_failing_shutdown_is_reported_by_close(tenant, marker):
    class Leaky(Handler):
        """Cannot let go."""

        name = "c.leaky"
        module = "c"
        safety_tier = "S0"

        def on_handle(self, request):
            return Outcome()

        def on_shutdown(self):
            raise OSError(f"locked by {marker}")

    d = make(tenant)
    d.register(ModuleSpec("c", ModuleConfig, (Leaky,)))
    d.dispatch("c.leaky")
    (problem,) = d.close()
    assert problem.code == "SHUTDOWN_FAILED" and "OSError" in problem.message
    assert problem.hint and marker not in repr(problem)


# -- refusals and bugs ------------------------------------------------------------------


def test_an_unknown_operation_suggests_the_closest(tenant):
    d = make(tenant)
    d.register(ModuleSpec("b", ModuleConfig, ()))
    e = err(d.dispatch("a.ecoh"))
    assert (e.code, e.category) == ("UNKNOWN_OPERATION", ErrorCategory.NOT_FOUND)
    assert e.hint.startswith("Did you mean `a.echo`?") and "Operations in `a`:" in e.hint
    e = err(d.dispatch("aa.echo"))
    assert "Did you mean `a.echo`?" in e.hint and "Modules: a, b." in e.hint
    e = err(d.dispatch("echo"))  # over the full names too
    assert "`a.echo`" in e.hint
    e = err(Dispatcher(tenant, {}, NullRunStore()).dispatch("a.echo"))
    assert e.code == "UNKNOWN_OPERATION" and "(none registered)" in e.hint


def test_an_operation_that_moved_says_where(tenant):
    """debox's storage.write_parquet: a person is sent to files.write, not to a close name."""
    e = err(make(tenant).dispatch("storage.write_parquet", scope="work", path="a.parquet"))
    assert e.code == "UNKNOWN_OPERATION"
    assert e.hint == "storage.write_parquet moved: use files.write (s.files.write(table, ...))"


def test_an_unexpected_exception_names_its_type_only(tenant, store, marker):
    res = make(tenant, store).dispatch("a.boom", dsn=f"oracle://scott:{marker}@db")
    e = err(res)
    assert (e.code, e.category) == ("UNEXPECTED_ERROR", ErrorCategory.INTERNAL)
    assert e.message == "ValueError in a.boom" and res.run_id in e.hint
    assert marker not in everything_said(res) and "oracle://" not in everything_said(res)
    assert marker not in repr(store.events) + repr(store.started_runs)
    assert store.events[-1] == ("finished", res.run_id, Status.FAILED)


def _os_error(number: int, winerror: int | None = None, to: str | None = None) -> OSError:
    """What a system call raises, on any system: Windows' own number is an attribute."""
    exc = OSError(number, "refused", "hunter2")
    exc.winerror = winerror
    if to is not None:  # of a rename
        exc.filename2 = to
    return exc


def _raising(exc: OSError) -> type[Handler]:
    class Writes(Handler):
        name = "deep.write"
        module = "deep"
        safety_tier = "S0"

        def on_handle(self, request):
            raise exc

    return Writes


@pytest.mark.parametrize(
    ("refused", "code", "hint"),
    [
        (_os_error(errno.ENAMETOOLONG), "PATH_TOO_LONG", LONG_PATHS_HINT),
        (_os_error(errno.ENOSPC), "DISK_FULL", "Free space"),
        (_os_error(errno.EINVAL, 39), "DISK_FULL", "Free space"),  # Windows, as a handle is full
        (_os_error(errno.EACCES, 32), "RESOURCE_BUSY", "Close the program"),
        (_os_error(errno.EACCES, 33), "RESOURCE_BUSY", "Close the program"),
        (_os_error(errno.EACCES, 5, to="there"), "RESOURCE_BUSY", "or you may not change it"),
    ],
    ids=["long path", "full disk", "full handle", "held", "locked", "move refused"],
)
def test_what_the_computer_refuses_is_no_bug_and_says_what_to_do(
    tenant, store, refused, code, hint
):
    """Whoever wrote there, and wherever."""
    d = make(tenant, store)
    d.register(ModuleSpec("deep", ModuleConfig, (_raising(refused),)))
    res = d.dispatch("deep.write")
    e = err(res)
    assert (e.code, e.category) == (code, ErrorCategory.RESOURCE)
    assert e.message.startswith("deep.write ") and hint in f"{e.message}. {e.hint}"
    assert "hunter2" not in everything_said(res)
    assert store.events[-1] == ("finished", res.run_id, Status.FAILED)


@pytest.mark.parametrize(
    "refused", [_os_error(errno.EACCES), _os_error(errno.EACCES, 5), _os_error(errno.EIO)]
)
def test_any_other_refusal_of_the_system_is_still_a_bug(tenant, store, refused):
    """No permission to read a file that toft made, say: nobody can put that right by a retry."""
    d = make(tenant, store)
    d.register(ModuleSpec("deep", ModuleConfig, (_raising(refused),)))
    assert err(d.dispatch("deep.write")).code == "UNEXPECTED_ERROR"


def test_what_is_closed_in_toft_s_home_is_no_bug_and_elsewhere_no_name_is_said(
    tenant, store, tmp_path, close
):
    inside, outside = toft_home() / "tenants/acme/lab", tmp_path / "elsewhere"
    d = make(tenant, store)
    for n, folder in enumerate((inside, outside)):
        folder.mkdir(parents=True)
        close(folder)
        spec = ModuleSpec(f"deep{n}", ModuleConfig, (_reads(folder, f"deep{n}"),))
        d.register(spec)
    e = err(d.dispatch("deep0.read"))
    assert e.code == "FOLDER_CLOSED" and str(inside) in e.message and str(inside) in e.hint
    res = d.dispatch("deep1.read")
    assert err(res).code == "UNEXPECTED_ERROR" and "elsewhere" not in everything_said(res)


def _reads(folder: Path, module_: str) -> type[Handler]:
    class Reads(Handler):
        name = f"{module_}.read"
        module = module_
        safety_tier = "S0"

        def on_handle(self, request):
            os.listdir(folder)

    return Reads


def test_a_handler_that_returns_no_outcome_is_a_bug(tenant):
    e = err(make(tenant).dispatch("a.wrong"))
    assert (e.code, e.message) == ("UNEXPECTED_ERROR", "TypeError in a.wrong")


@dataclass(frozen=True, kw_only=True)
class UrlParams(Params):
    url: str

    def __post_init__(self) -> None:
        if "@" in self.url:  # a params class's own rule, and a careless message
            raise ValueError(f"url holds a login: {self.url}")


class Fetch(Handler):
    """Fetches a URL."""

    name = "u.fetch"
    module = "u"
    params_cls = UrlParams
    safety_tier = "S0"

    def on_handle(self, request):  # pragma: no cover - its params never build
        return Outcome()


def test_a_bug_while_building_params_is_unexpected_error_and_never_raised(tenant, store, marker):
    d = make(tenant, store)
    d.register(ModuleSpec("u", ModuleConfig, (Fetch,)))
    res = d.dispatch("u.fetch", url=f"https://u:{marker}@h")
    e = err(res)
    assert (e.code, e.message) == ("UNEXPECTED_ERROR", "ValueError in u.fetch")
    assert marker not in everything_said(res)
    assert store.events == []  # nothing ran: not recorded


class Malformed(Handler):
    """Returns an outcome that cannot be a result."""

    name = "u.malformed"
    module = "u"
    safety_tier = "S0"

    def on_handle(self, request):
        if request.params == Params():
            return Outcome(status="weird")  # type: ignore[arg-type]
        return Outcome()


class NotAReport(Malformed):
    """Returns a report that is no mapping."""

    name = "u.notareport"

    def on_handle(self, request):
        return Outcome(report=5)  # type: ignore[arg-type]


def test_an_outcome_that_cannot_be_a_result_is_unexpected_error_and_recorded_as_failed(
    tenant, store
):
    d = make(tenant, store)
    d.register(ModuleSpec("u", ModuleConfig, (Malformed, NotAReport)))
    for operation, kind in (("u.malformed", "ValueError"), ("u.notareport", "TypeError")):
        res = d.dispatch(operation)
        e = err(res)
        assert (e.code, e.message) == ("UNEXPECTED_ERROR", f"{kind} in {operation}")
        assert store.events[-2:] == [
            ("started", res.run_id, operation),
            ("finished", res.run_id, Status.FAILED),
        ]


def test_a_failure_without_an_error_gets_one_the_same_as_raise_for_error_gives(tenant):
    res = make(tenant).dispatch("a.silent")
    e = err(res)
    assert (e.code, e.category) == ("FAILED_WITHOUT_ERROR", ErrorCategory.INTERNAL)
    bare = ExecutionResult(run_id=res.run_id, operation="a.silent", status=Status.FAILED)
    with pytest.raises(HandlerError) as raised:
        bare.raise_for_error()
    assert Issue.from_error(raised.value) == e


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


def test_the_run_store_gets_each_run_with_sanitized_params(tenant, store, marker):
    d = make(replace(tenant, environment="dev"), store)
    d.register(ModuleSpec("c", ModuleConfig, (Login,)))
    res = d.dispatch("c.login", user="scott", password=marker, binds={"id": marker})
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
    assert marker not in repr(store.started_runs)


def test_a_failing_run_store_never_fails_the_run_and_says_so(tenant, store):
    store.fails["started"] = itertools.repeat(OSError("disk full"))
    res = make(tenant, store).dispatch("a.echo", name="x")
    assert res.ok
    (note,) = res.warnings
    assert note.code == "RUN_NOT_RECORDED" and "OSError" in note.message
    assert "toft doctor" in note.hint


def test_a_busy_run_history_says_another_process_holds_it(tenant, store):
    def busy(run):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "busy", "wait")

    store.started = busy
    (note,) = make(tenant, store).dispatch("a.echo", name="x").warnings
    assert "CATALOG_BUSY" in note.message and "Another toft process" in note.hint


def test_finishing_a_run_is_tried_twice(tenant, store):
    finished = store.finished

    def flaky(result, **log):
        if store.events[-1][0] != "retry":
            store.events.append(("retry",))
            raise OSError("blip")
        finished(result, **log)

    store.finished = flaky
    res = make(tenant, store).dispatch("a.echo", name="x")
    assert not res.warnings and store.events[-1] == ("finished", res.run_id, Status.SUCCESS)


def test_a_call_stopped_with_ctrl_c_is_recorded_as_cancelled(tenant, store):
    class Stop(Handler):
        """Interrupted."""

        name = "c.stop"
        module = "c"
        safety_tier = "S0"

        def on_handle(self, request):
            raise KeyboardInterrupt

    d = make(tenant, store)
    d.register(ModuleSpec("c", ModuleConfig, (Stop,)))
    with pytest.raises(KeyboardInterrupt) as e:
        d.dispatch("c.stop")
    assert store.events[-1][0] == "cancelled" and store.events[-1][2] == "KeyboardInterrupt"
    assert cancelled_run(e.value) == store.events[-1][1]  # the CLI reports that run
    assert cancelled_run(KeyboardInterrupt()) is None


def test_a_cancelled_child_names_its_outermost_run(tenant, store, monkeypatch):
    def stop(self, request):
        raise KeyboardInterrupt

    monkeypatch.setattr(Child, "on_handle", stop)
    with pytest.raises(KeyboardInterrupt) as e:
        family(tenant, store).dispatch("a.parent")
    started = [event[1] for event in store.events if event[0] == "started"]
    assert len(started) == 2 and cancelled_run(e.value) == started[0]  # the parent's


# -- child dispatch ---------------------------------------------------------------------


class Child(Handler):
    """Records its request; fails when asked to."""

    name = "b.child"
    module = "b"
    params_cls = EchoParams
    safety_tier = "S0"

    def on_handle(self, request):
        SEEN.append(request)
        if request.params.name == "fail":
            raise HandlerError(
                ErrorCategory.CONFLICT, "CHILD_BROKE", "child broke", "Fix the child."
            )
        return Outcome(report={"token": request.params.token}, value=[1, 2])


@dataclass(frozen=True, kw_only=True)
class ParentParams(Params):
    child_name: str = "ok"
    check_child: bool = True


CAUGHT: list[HandlerError] = []


class Parent(Handler):
    """Calls the child."""

    name = "a.parent"
    module = "a"
    params_cls = ParentParams
    safety_tier = "S0"

    def on_handle(self, request):
        SEEN.append(request)
        p = request.params
        try:
            res = self.context.dispatch(
                "b.child", value="v", check=p.check_child, name=p.child_name, token="internal-ok"
            )
        except HandlerError as exc:
            CAUGHT.append(exc)
            raise
        return Outcome(report={"child_status": res.status.value}, value=res.value)


class Loop(Handler):
    """Calls itself forever."""

    name = "a.loop"
    module = "a"
    safety_tier = "S0"

    def on_handle(self, request):
        return Outcome(value=self.context.dispatch("a.loop").value)


def family(tenant: Tenant, store=None) -> Dispatcher:
    d = Dispatcher(tenant, {}, store or NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Parent, Loop, Echo)))
    d.register(ModuleSpec("b", ModuleConfig, (Child,)))
    return d


def test_a_child_runs_on_the_same_dispatcher_and_tenant_with_its_caller_and_parent(tenant, store):
    res = family(tenant, store).dispatch("a.parent")
    assert res.ok and res.value == [1, 2]
    parent, child = SEEN
    assert (parent.caller, parent.parent_run_id) == (None, None)
    assert (child.caller, child.parent_run_id) == ("a", parent.run_id)
    assert child.value == "v"
    assert child.params.token == "internal-ok"  # a child may set an internal field
    started = store.started_runs
    assert [(r["operation"], r["caller"], r["parent_run_id"]) for r in started] == [
        ("a.parent", None, None),
        ("b.child", "a", parent.run_id),
    ]
    assert [e[0] for e in store.events] == ["started", "started", "finished", "finished"]


def test_who_waits_for_a_call_is_told_its_runs_as_history_has_them(tenant, store):
    told: list[RunStart] = []

    def tell(run: RunStart) -> None:
        assert run.run_id in [one["run_id"] for one in store.started_runs]  # it can be looked up
        told.append(run)

    d = family(tenant, store)
    with runs_told(tell):
        res = d.dispatch("a.parent")
        assert [(r.run_id == res.run_id, r.parent_run_id) for r in told] == [
            (True, None),
            (False, res.run_id),
        ]
        store.fails["started"] = iter([OSError("disk full")] * 2)
        assert d.dispatch("a.parent").ok  # it runs, and history lost it
        assert family(tenant).dispatch("a.parent").ok  # one that keeps no history
        assert len(told) == 2
    assert d.dispatch("a.parent").ok  # nobody waits for this one
    assert len(told) == 2 and len(store.started_runs) == 4


def test_a_child_gets_the_parents_tenant(tenant):
    seen: list = []

    class Peek(Handler):
        """Sees its tenant."""

        name = "b.peek"
        module = "b"
        safety_tier = "S0"

        def on_handle(self, request):
            seen.append(self.context.tenant)
            return Outcome()

    class Calls(Handler):
        """Calls peek."""

        name = "a.calls"
        module = "a"
        safety_tier = "S0"

        def on_handle(self, request):
            seen.append(self.context.tenant)
            self.context.dispatch("b.peek")
            return Outcome()

    d = Dispatcher(tenant, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Calls,)))
    d.register(ModuleSpec("b", ModuleConfig, (Peek,)))
    assert d.dispatch("a.calls").ok
    assert seen == [tenant, tenant] and seen[1] is tenant


def test_a_failed_child_raises_in_its_parent_unless_check_is_false(tenant):
    res = family(tenant).dispatch("a.parent", child_name="fail")
    e = err(res)
    child_run = SEEN[1].run_id
    assert (e.code, e.message, e.hint, e.category) == (
        "CHILD_BROKE",
        "child broke",
        f"Fix the child. (child run {child_run})",
        ErrorCategory.CONFLICT,
    )
    assert CAUGHT[-1].code == "CHILD_BROKE"
    res = family(tenant).dispatch("a.parent", child_name="fail", check_child=False)
    assert res.ok and dict(res.report) == {"child_status": "failed"}


class Grandparent(Handler):
    """Calls the parent, which calls the child."""

    name = "g.top"
    module = "g"
    safety_tier = "S0"

    def on_handle(self, request):
        SEEN.append(request)
        self.context.dispatch("a.parent", child_name="fail")
        return Outcome()  # pragma: no cover - the child fails


def test_a_failure_deep_down_names_the_child_run_and_where_it_failed(tenant):
    d = family(tenant)
    d.register(ModuleSpec("g", ModuleConfig, (Grandparent,)))
    e = err(d.dispatch("g.top"))
    _, parent, child = SEEN
    assert e.hint == (
        f"Fix the child. (child run {parent.run_id}; failed 2 levels down, in run {child.run_id})"
    )


@dataclass(frozen=True, kw_only=True)
class AskParams(Params):
    of: str
    then_fails: bool = False
    in_a_thread: bool = False


class Folder(Handler):
    """Give what is asked for, and a warning beside it."""

    name = "b.folder"
    module = "b"
    safety_tier = "S0"
    warns_caller = True

    def on_handle(self, request):
        return Outcome(value="here", warnings=(Issue("NOT_WELL", "the folder is not well"),))


class Loud(Folder):
    """The same, of an operation whose warnings are its caller's to hand on."""

    name = "b.loud"
    warns_caller = False


class Asks(Handler):
    """Asks for a folder, and drops what is said with it."""

    name = "a.asks"
    module = "a"
    params_cls = AskParams
    safety_tier = "S0"

    def on_handle(self, request):
        p, got = request.params, []

        def ask() -> None:
            got.append(self.context.dispatch(p.of).value)

        if p.in_a_thread:
            thread = threading.Thread(target=ask)
            thread.start()
            thread.join()
        else:
            ask()
        assert got == ["here"]
        if p.then_fails:
            raise HandlerError(ErrorCategory.CONFLICT, "BROKE", "it broke", "Mend it.")
        return Outcome(warnings=(Issue("MINE", "of its own"),))


class AsksOne(Handler):
    """Calls the one that asks."""

    name = "g.asks_one"
    module = "g"
    safety_tier = "S0"

    def on_handle(self, request):
        self.context.dispatch("a.asks", of="b.folder")
        return Outcome()


@pytest.mark.parametrize("more", [{}, {"in_a_thread": True}], ids=["in its thread", "in another"])
def test_what_a_child_warns_its_caller_of_is_a_warning_of_that_call(tenant, more):
    d = Dispatcher(tenant, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Asks,)))
    d.register(ModuleSpec("b", ModuleConfig, (Folder, Loud)))
    d.register(ModuleSpec("g", ModuleConfig, (AsksOne,)))

    def codes(operation: str, **params) -> list[str]:
        return [one.code for one in d.dispatch(operation, **params).warnings]

    assert codes("a.asks", of="b.folder", **more) == ["MINE", "NOT_WELL"]
    assert codes("a.asks", of="b.loud", **more) == ["MINE"]  # another's stay with its caller
    assert codes("a.asks", of="b.folder", **more) == ["MINE", "NOT_WELL"]  # once for each call
    failed = d.dispatch("a.asks", of="b.folder", then_fails=True, **more)
    assert err(failed).code == "BROKE" and [w.code for w in failed.warnings] == ["NOT_WELL"]
    assert codes("g.asks_one") == []  # its caller alone: what `a.asks` warns of is its own


def test_a_child_dispatch_that_loops_is_stopped_with_a_short_hint(tenant):
    e = err(family(tenant).dispatch("a.loop"))
    assert (e.code, e.category) == ("DISPATCH_TOO_DEEP", ErrorCategory.INTERNAL)
    assert "failed 9 levels down" in e.hint
    assert len(re.findall(r"run [0-9A-Z]{26}", e.hint)) == 2  # the first and the last only
    assert len(e.hint) < 250


def test_only_a_context_the_dispatcher_gave_can_dispatch_a_child(tenant):
    d = make(tenant)
    forged = HandlerContext(tenant, ModuleConfig(), "vault", d)  # acting as another module
    res = forged.dispatch("a.echo", check=False, name="x")
    e = err(res)
    assert (e.code, e.category) == ("NOT_A_HANDLER_CONTEXT", ErrorCategory.PERMISSION)
    assert "self.context.dispatch" in e.hint
    with pytest.raises(HandlerError) as raised:
        d.dispatch_child(forged, "a.echo", name="x").raise_for_error()
    assert raised.value.code == "NOT_A_HANDLER_CONTEXT"
    with pytest.raises(HandlerError) as raised, forged.waits_for(lambda: None):
        pass  # nor say that the call can be cancelled
    assert raised.value.code == "NOT_A_HANDLER_CONTEXT"
    assert SEEN == []


# -- child-only operations --------------------------------------------------------------


def test_a_hidden_child_only_operation_runs_only_as_a_child(tenant, store):
    seen: list = []

    class Inner(Handler):
        """Runs only for another module."""

        name = "c.inner"
        module = "c"
        safety_tier = "S0"
        hidden = True
        child_only = True

        def on_handle(self, request):
            seen.append(request.caller)
            return Outcome()

    class Outer(Handler):
        """Calls it."""

        name = "c.outer"
        module = "c"
        safety_tier = "S0"

        def on_handle(self, request):
            self.context.dispatch("c.inner")
            return Outcome()

    d = make(tenant, store)
    d.register(ModuleSpec("c", ModuleConfig, (Inner, Outer)))
    e = err(d.dispatch("c.inner"))
    assert (e.code, e.category) == ("CHILD_ONLY", ErrorCategory.PERMISSION)
    assert "c.inner" in e.message and "toft c --help" in e.hint
    assert store.events == [] and seen == []  # refused before anything ran: not recorded
    assert d.dispatch("c.outer").ok and seen == ["c"]


# -- archived tenants -------------------------------------------------------------------


class Write(Handler):
    """Changes something."""

    name = "w.write"
    module = "w"
    safety_tier = "S1"

    def on_handle(self, request):
        return Outcome()


class Drop(Write):
    """Changes something for good."""

    name = "w.drop"
    safety_tier = "S2"


class Look(Write):
    """Reads something."""

    name = "w.look"
    safety_tier = "S0"


def test_an_archived_tenant_refuses_s1_and_s2_and_still_runs_s0(tenant, store):
    d = Dispatcher(replace(tenant, archived=True), {}, store)
    d.register(ModuleSpec("w", ModuleConfig, (Write, Drop, Look)))
    for operation in ("w.write", "w.drop"):
        e = err(d.dispatch(operation))
        assert (e.code, e.category) == ("TENANT_ARCHIVED", ErrorCategory.PERMISSION)
        assert "acme" in e.message and operation in e.message
        assert e.hint == "toft tenant unarchive acme"
    assert store.events == []  # refused before anything ran: not recorded
    assert d.dispatch("w.look").ok
    live = Dispatcher(tenant, {}, NullRunStore())
    live.register(ModuleSpec("w", ModuleConfig, (Write, Drop, Look)))
    assert live.dispatch("w.write").ok and live.dispatch("w.drop").ok


def test_a_change_an_s0_call_makes_is_refused_where_any_other_is(tenant):
    """`refuse_changes`: what a doctor's --repair calls, which its S0 tier lets through."""
    refuse_changes(tenant, "fake.doctor --repair")
    for change, code in (
        ({"archived": True}, "TENANT_ARCHIVED"),
        ({"read_only": True}, "PERSONAL_READ_ONLY"),
    ):
        with pytest.raises(HandlerError) as e:
            refuse_changes(replace(tenant, **change), "fake.doctor --repair")
        assert e.value.code == code and "fake.doctor --repair" in e.value.message


def test_a_child_that_would_change_an_archived_tenant_is_refused_too(tenant):
    class Reads(Handler):
        """Reads, then tries to write."""

        name = "r.reads"
        module = "r"
        safety_tier = "S0"

        def on_handle(self, request):
            self.context.dispatch("w.write")
            return Outcome()

    d = Dispatcher(replace(tenant, archived=True), {}, NullRunStore())
    d.register(ModuleSpec("w", ModuleConfig, (Write,)))
    d.register(ModuleSpec("r", ModuleConfig, (Reads,)))
    assert err(d.dispatch("r.reads")).code == "TENANT_ARCHIVED"
