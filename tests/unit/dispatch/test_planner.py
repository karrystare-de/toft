"""The planner: what main works out before a call runs in a runtime (features, answers,
children, deferred writes), the `plan()` hook, the ticket a plan builds, and `dispatch_for`.

The vault and storage here are fakes, registered through the Dispatcher like any module."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from importlib import metadata
from pathlib import PurePosixPath

import pytest

from toft.contracts import Call, ErrorCategory, Status, Ticket
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    HandlerError,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Plan,
    Planner,
    Request,
    call_of,
    ticket_params,
)
from toft.dispatch import planner as planner_module

SEEN: list[tuple[str, str | None]] = []  # (operation, the caller it saw)
SECRET = "s3cr3t-planner-marker"
# each profile's platform, as the fake vault resolves it
PLATFORMS = {"prod": "oracle", "other": "oracle", "lab": "mystery", "typo": "oracel"}


@pytest.fixture(autouse=True)
def _reset():
    SEEN.clear()


# -- a fake vault --------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str


class Resolve(Handler):
    """Resolve a profile: its platform and settings, never its secret."""

    name = "vault.resolve"
    module = "vault"
    params_cls = NameParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        platform = PLATFORMS[request.params.name]
        return Outcome(report={"platform": platform, "settings": {"host": "h"}})


class Secret(Handler):
    """Give a profile's secret to the planner."""

    name = "vault.secret"
    module = "vault"
    params_cls = NameParams
    safety_tier = "S2"  # not S0: only the planner's own `profile` may fetch it
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome(report={"secret": SECRET})


VAULT = ModuleSpec("vault", ModuleConfig, (Resolve, Secret))

# -- a fake storage ------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PathParams(Params):
    write: bool = False
    tags: tuple[str, ...] = ()


class PathOp(Handler):
    """Resolve a path."""

    name = "storage.path"
    module = "storage"
    params_cls = PathParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome(report={"path": PurePosixPath("/lake/t"), "kinds": {"b", "a"}})


class Raw(Handler):
    """A read whose report holds a value JSON cannot carry."""

    name = "storage.raw"
    module = "storage"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome(report={"head": SECRET.encode()})


@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    path: str


class WriteFile(Handler):
    """Write a file."""

    name = "storage.write_file"
    module = "storage"
    params_cls = WriteParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome()


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    name: str
    id: str | None = field(default=None, metadata={"internal": True})


class Keep(Handler):
    """Keep a named thing under an id main allocates."""

    name = "storage.keep"
    module = "storage"
    params_cls = KeepParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome()


STORAGE = ModuleSpec("storage", ModuleConfig, (PathOp, Raw, WriteFile, Keep))

# -- a plugin with runtime operations ------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class QueryParams(Params):
    conn: str | None = field(default=None, metadata={"complete": "profile"})
    sql: str = "select 1"


class Bare(Handler):
    """A runtime operation with a profile param and no plan() hook."""

    name = "fake.bare"
    module = "fake"
    params_cls = QueryParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in a runtime
        raise AssertionError("planned, never run here")


class Query(Bare):
    """Asks storage for a path while it is planned."""

    name = "fake.query"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.ask("storage.path", tags=("b", "a"))


class Outer(Bare):
    """Plans a child and a feature of its own."""

    name = "fake.outer"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("fake.query", conn="other")
        planner.feature("extra")


class MainOp(Handler):
    """Runs in main only."""

    name = "fake.mainop"
    module = "fake"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Refuser(Handler):
    """Tries to act for another module without being the executor's."""

    name = "fake.refuse"
    module = "fake"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch_for("vault", "storage.path")
        return Outcome()


class OracleConfig(ConnectorConfig):
    pass


FAKE = ModuleSpec(
    "fake",
    ModuleConfig,
    (Bare, Query, Outer, MainOp, Refuser),
    connector_configs={"oracle": OracleConfig},
)

# -- the executor's module -----------------------------------------------------------------


class Acts(Handler):
    """The executor's module acting for a plugin."""

    name = "exec.act"
    module = "exec"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        done = self.context.dispatch_for("fake", "storage.path")
        return Outcome(report={"path": str(done.report["path"])})


EXEC = ModuleSpec("exec", ModuleConfig, (Acts,), executor=lambda context: None)


def make(tenant, store=None) -> Dispatcher:
    d = Dispatcher(replace(tenant, environment="dev"), {}, store or NullRunStore())
    for spec in (FAKE, VAULT, STORAGE, EXEC):
        d.register(spec)
    return d


def planner(d: Dispatcher, module: str = "fake", **kw) -> Planner:
    return Planner(d._context(module), run_id="R1", temp_scope=kw.pop("temp_scope", None), **kw)


def ops(plan: Plan) -> list[str]:
    return [a.call.operation for a in plan.answers]


def error_of(call) -> HandlerError:
    with pytest.raises(HandlerError) as raised:
        call()
    assert raised.value.hint, f"{raised.value.code} has no hint"
    return raised.value


# -- the base feature and profile params ---------------------------------------------------


def test_a_runtime_operation_without_a_hook_gets_its_base_feature_and_its_profiles(tenant):
    plan = planner(make(tenant)).plan(Bare, QueryParams(conn="prod"))
    assert plan.features == ("fake", "fake[oracle]")
    assert ops(plan) == ["vault.resolve", "vault.secret"]
    assert plan.children == () and plan.deferred == ()


def test_a_hook_runs_after_the_base_feature_and_the_profiles(tenant):
    plan = planner(make(tenant)).plan(Query, QueryParams(conn="prod"))
    assert plan.features == ("fake", "fake[oracle]")
    assert ops(plan) == ["vault.resolve", "vault.secret", "storage.path"]


def test_a_profile_param_left_out_plans_no_profile(tenant):
    plan = planner(make(tenant)).plan(Bare, QueryParams())
    assert plan.features == ("fake",) and plan.answers == ()
    assert SEEN == []


# -- profile -------------------------------------------------------------------------------


def test_profile_adds_the_owners_engine_feature_and_keeps_two_answers(tenant):
    p = planner(make(tenant))
    report = p.profile("prod")
    assert report == {"platform": "oracle", "settings": {"host": "h"}}  # never the secret
    plan = p.finish()
    assert plan.features == ("fake[oracle]",)
    assert [(a.call.module, a.call.operation, dict(a.call.params)) for a in plan.answers] == [
        ("fake", "vault.resolve", {"name": "prod"}),
        ("fake", "vault.secret", {"name": "prod"}),
    ]
    assert dict(plan.answers[1].report) == {"secret": SECRET}  # the job gets it from the ticket
    assert SEEN == [("vault.resolve", "fake"), ("vault.secret", "fake")]


def test_a_platform_no_plugin_owns_is_refused_before_the_secret_is_fetched(tenant):
    p = planner(make(tenant))
    e = error_of(lambda: p.profile("lab"))
    assert (e.code, e.category) == ("PROFILE_PLATFORM_UNOWNED", ErrorCategory.INVALID_INPUT)
    assert "'lab'" in e.message and "'mystery'" in e.message
    assert "oracle" in e.hint
    assert "Did you mean `oracle`?" in error_of(lambda: p.profile("typo")).hint
    assert ("vault.secret", "fake") not in SEEN
    assert "vault.secret" not in ops(p.finish())


def test_a_profile_planned_twice_is_fetched_once(tenant):
    p = planner(make(tenant))
    assert p.profile("prod") == p.profile("prod")
    assert [op for op, _ in SEEN] == ["vault.resolve", "vault.secret"]
    assert ops(p.finish()) == ["vault.resolve", "vault.secret"]


# -- ask -----------------------------------------------------------------------------------


def test_ask_runs_a_read_now_as_the_plugins_module_and_keeps_its_report(tenant):
    plan = planner(make(tenant)).plan(Query, QueryParams())
    assert SEEN == [("storage.path", "fake")]
    (answer,) = plan.answers
    assert answer.call.to_dict() == {
        "module": "fake",
        "operation": "storage.path",
        "params": {"write": False, "tags": ["b", "a"]},  # defaults too, as JSON
    }
    # kept as JSON values, as the runtime will see it: a path as text, a set sorted
    assert answer.to_dict()["report"] == {"path": "/lake/t", "kinds": ["a", "b"]}


def test_ask_returns_the_report_as_the_runtime_will_see_it(tenant):
    assert planner(make(tenant)).ask("storage.path") == {"path": "/lake/t", "kinds": ["a", "b"]}


def test_ask_refuses_an_operation_that_may_write(tenant):
    d = make(tenant)
    for p in (planner(d), planner(d, dry_run=True), Planner.for_explain(d._context("fake"))):
        e = error_of(lambda p=p: p.ask("storage.write_file", path="x"))
        assert (e.code, e.category) == ("ASK_NOT_READ_ONLY", ErrorCategory.INVALID_INPUT)
        assert "S1" in e.message
        assert "planner.defer('storage.write_file'" in e.hint
        assert p.finish().answers == ()
    assert SEEN == []  # it never ran
    assert error_of(lambda: planner(d).ask("vault.secret", name="prod")).code == (
        "ASK_NOT_READ_ONLY"  # a plugin cannot ask for a secret: only `profile` fetches it
    )


def test_ask_and_defer_refuse_a_runtime_operation(tenant):
    for p in (planner(make(tenant)), planner(make(tenant), dry_run=True)):
        for verb in (p.ask, p.defer):
            e = error_of(lambda verb=verb: verb("fake.query"))
            assert e.code == "NOT_A_MAIN_OPERATION"
            assert "planner.child('fake.query'" in e.hint
        assert p.finish().answers == () and p.finish().deferred == ()


def test_an_answer_json_cannot_carry_is_not_json_naming_its_type_never_its_value(tenant):
    e = error_of(lambda: planner(make(tenant)).ask("storage.raw"))
    assert (e.code, e.category) == ("NOT_JSON", ErrorCategory.INVALID_INPUT)
    assert e.message == "the report of storage.raw holds a bytes, which JSON cannot carry"
    assert SECRET not in f"{e.message} {e.hint}"


def test_planned_calls_raise_the_dispatchers_own_errors(tenant):
    p = planner(make(tenant))
    unknown = error_of(lambda: p.child("fake.qeury"))
    assert unknown.code == "UNKNOWN_OPERATION" and "fake.query" in unknown.hint
    assert error_of(lambda: p.ask("storage.path", bogus=1)).code == "INVALID_PARAMS"
    assert error_of(lambda: p.defer("storage.keep", nmae="a")).code == "INVALID_PARAMS"


# -- child ---------------------------------------------------------------------------------


def test_a_child_is_planned_too_and_its_features_and_answers_merged(tenant):
    plan = planner(make(tenant)).plan(Outer, QueryParams())
    assert plan.features == ("fake", "fake[oracle]", "extra")
    assert [c.to_dict() for c in plan.children] == [
        {
            "module": "fake",
            "operation": "fake.query",
            "params": {"conn": "other", "sql": "select 1"},
        }
    ]
    assert ops(plan) == ["vault.resolve", "vault.secret", "storage.path"]


def test_a_child_in_another_module_asks_as_that_module(tenant):
    d = make(tenant)

    class Hand(Bare):
        """Hands its work to the fake plugin."""

        name = "other.hand"
        module = "other"

        @classmethod
        def plan(cls, params: Params, planner: Planner) -> None:
            planner.child("fake.query")

    d.register(ModuleSpec("other", ModuleConfig, (Hand,)))
    plan = planner(d, "other").plan(Hand, QueryParams())
    assert [(c.module, c.operation) for c in plan.children] == [("other", "fake.query")]
    assert plan.features == ("other", "fake")
    assert [a.call.module for a in plan.answers] == ["fake"]  # asked by the child's module
    assert SEEN == [("storage.path", "fake")]


def test_child_refuses_an_operation_that_runs_in_main(tenant):
    e = error_of(lambda: planner(make(tenant)).child("fake.mainop"))
    assert (e.code, e.category) == ("NOT_A_RUNTIME_OPERATION", ErrorCategory.INVALID_INPUT)
    assert "`ask`" in e.hint and "`defer`" in e.hint


class _Loop(Bare):
    """Plans itself as its child."""

    name = "cyc.loop"
    module = "cyc"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("cyc.loop")


class _Ping(Bare):
    """Plans pong."""

    name = "cyc.ping"
    module = "cyc"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("cyc.pong")


class _Pong(_Ping):
    """Plans ping."""

    name = "cyc.pong"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("cyc.ping")


class _Twice(Bare):
    """Plans two children that each plan the same leaf."""

    name = "cyc.twice"
    module = "cyc"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("cyc.left")
        planner.child("cyc.right")


class _Left(_Twice):
    """Plans the leaf."""

    name = "cyc.left"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("cyc.leaf")


class _Right(_Left):
    """Plans the leaf too."""

    name = "cyc.right"


class _Leaf(_Twice):
    """Plans nothing."""

    name = "cyc.leaf"
    plan = Handler.plan


def cycles(tenant) -> Dispatcher:
    d = make(tenant)
    d.register(ModuleSpec("cyc", ModuleConfig, (_Loop, _Ping, _Pong, _Twice, _Left, _Right, _Leaf)))
    return d


def test_a_child_that_loops_back_is_a_plan_cycle(tenant):
    d = cycles(tenant)
    e = error_of(lambda: planner(d, "cyc").plan(_Loop, QueryParams()))
    assert (e.code, e.category) == ("PLAN_CYCLE", ErrorCategory.INVALID_INPUT)
    assert "cyc.loop → cyc.loop" in e.hint
    e = error_of(lambda: planner(d, "cyc").plan(_Ping, QueryParams()))
    assert e.code == "PLAN_CYCLE" and "cyc.ping → cyc.pong → cyc.ping" in e.hint


def test_the_same_child_planned_by_two_siblings_is_fine(tenant):
    plan = planner(cycles(tenant), "cyc").plan(_Twice, QueryParams())
    # in planning order, depth first; the leaf they both plan is listed once
    assert [c.operation for c in plan.children] == ["cyc.left", "cyc.leaf", "cyc.right"]


# -- defer ---------------------------------------------------------------------------------


def test_each_defer_grants_one_write_and_allocates_new_ids(tenant):
    p = planner(make(tenant))
    assert p.defer("storage.write_file", path_under="out", path="out") == {}
    first = p.defer("storage.keep", name="a", allocate=("id",))
    second = p.defer("storage.keep", name="a", allocate=("id",))
    folder, kept, again = p.finish().deferred  # two identical defers are two grants
    assert (folder.path_under, dict(folder.ids)) == ("out", {})
    assert set(first) == {"id"} and first["id"] != second["id"]
    assert dict(kept.ids) == first and dict(again.ids) == second
    assert kept.call.to_dict() == {  # the grant names the call with main's id
        "module": "fake",
        "operation": "storage.keep",
        "params": {"name": "a", "id": first["id"]},
    }
    assert kept.path_under is None
    assert SEEN == []  # nothing ran: main runs it after the call


def test_defer_refuses_an_allocate_name_that_is_not_a_free_param(tenant):
    for p in (planner(make(tenant)), planner(make(tenant), dry_run=True)):
        e = error_of(lambda p=p: p.defer("storage.keep", name="a", allocate=("idd",)))
        assert (e.code, e.category) == ("INVALID_ALLOCATE", ErrorCategory.INVALID_INPUT)
        assert "`idd`" in e.message
        assert "Did you mean `id`?" in e.hint and "name, id" in e.hint
        e = error_of(lambda p=p: p.defer("storage.keep", name="a", id="mine", allocate=("id",)))
        assert e.code == "INVALID_ALLOCATE" and "`id`" in e.message
        assert "mine" not in f"{e.message} {e.hint}"
        assert p.finish().deferred == ()


def test_path_under_grants_a_folder_for_storage_write_file_only(tenant):
    for p in (planner(make(tenant)), planner(make(tenant), dry_run=True)):
        e = error_of(lambda p=p: p.defer("storage.keep", path_under="out", name="a"))
        assert (e.code, e.category) == ("PATH_UNDER_NOT_SUPPORTED", ErrorCategory.INVALID_INPUT)
        assert "storage.write_file" in e.hint
        assert p.finish().deferred == ()


# -- dry run and explain -------------------------------------------------------------------


def test_a_dry_run_plan_holds_no_deferred_write_and_refuses_a_write_ask(tenant):
    p = planner(make(tenant), dry_run=True)
    ids = p.defer("storage.keep", name="a", allocate=("id",))
    assert set(ids) == {"id"} and ids["id"]  # its ids still, for a plan hook that needs them
    e = error_of(lambda: p.ask("storage.path", write=True))
    assert (e.code, e.category) == ("PLAN_WRITE_IN_DRY_RUN", ErrorCategory.INVALID_INPUT)
    assert "defer" in e.hint
    assert p.ask("storage.path")["path"] == "/lake/t"  # a read still runs
    assert p.finish().deferred == ()
    assert ("storage.keep", "fake") not in SEEN


def test_explain_plans_the_same_way_and_never_fetches_the_secret(tenant):
    p = Planner.for_explain(make(tenant)._context("fake"))
    assert p.profile("prod")["platform"] == "oracle"  # the profile is still resolved
    assert p.defer("storage.keep", name="a", allocate=("id",))["id"]
    assert error_of(lambda: p.ask("storage.path", write=True)).code == "PLAN_WRITE_IN_DRY_RUN"
    plan = p.plan(Query, QueryParams(conn="prod"))
    assert plan.features == ("fake[oracle]", "fake")
    assert ops(plan) == ["vault.resolve", "storage.path"] and plan.deferred == ()
    assert ("vault.secret", "fake") not in SEEN
    assert p.dry_run and p.explain


# -- use_runtime ---------------------------------------------------------------------------


def test_use_runtime_names_the_runtime_the_call_must_run_in(tenant):
    p = planner(make(tenant), temp_scope="t1")
    assert p.finish().runtime is None
    p.use_runtime("pipe-orders", made_for="01PIPELINE")
    plan = p.finish()
    assert (plan.runtime, plan.made_for) == ("pipe-orders", "01PIPELINE")
    assert plan.ticket(operation="fake.query", params={}, configs={}).runtime == "pipe-orders"


# -- the ticket ----------------------------------------------------------------------------


def test_a_plan_builds_a_ticket_with_what_it_planned(tenant):
    d = make(tenant)
    p = planner(d, temp_scope="t1")
    p.defer("storage.keep", name="a", allocate=("id",))
    plan = p.plan(Outer, QueryParams())
    t = plan.ticket(
        operation="fake.outer",
        params={"sql": "x"},
        configs={"fake": {"scope": None}},
        value_in="t1/value.arrow",
        caller="query",
    )
    assert isinstance(t, Ticket) and t.ticket_id
    assert (t.tenant, t.environment, t.run_id, t.temp) == ("acme", "dev", "R1", "t1")
    assert (t.operation, dict(t.params), t.caller, t.value_in) == (
        "fake.outer",
        {"sql": "x"},
        "query",
        "t1/value.arrow",
    )
    assert t.toft_version == metadata.version("toft")
    assert (t.features, t.answers, t.children, t.deferred) == (
        plan.features,
        plan.answers,
        plan.children,
        plan.deferred,
    )
    assert t.planned_at == plan.planned_at
    assert Ticket.from_bytes(t.to_bytes()).to_dict() == t.to_dict()  # it crosses as it is


def test_the_plan_time_is_mains_local_time_when_planning_started(tenant, monkeypatch):
    zone = timezone(timedelta(hours=-5))
    start = datetime(2020, 1, 1, 23, 59, 58, tzinfo=zone)
    clock = (start + timedelta(seconds=i) for i in range(100))  # it ticks past midnight
    monkeypatch.setattr(planner_module, "_local_now", lambda: next(clock))
    p = planner(make(tenant), temp_scope="t1")
    assert p.planned_at == start
    plan = p.plan(Outer, QueryParams())  # its child is planned at the same time
    assert plan.planned_at == start
    t = plan.ticket(operation="fake.outer", params={}, configs={})
    assert t.to_dict()["planned_at"] == "2020-01-01T23:59:58-05:00"  # main's offset, not UTC


def test_the_plan_time_has_mains_own_offset_by_default(tenant):
    when = planner(make(tenant)).planned_at
    assert when.utcoffset() is not None
    assert when.utcoffset() == datetime.now().astimezone().utcoffset()


def test_a_ticket_names_mains_version_of_each_plugin_its_calls_name(tenant):
    plan = planner(make(tenant), temp_scope="t1").plan(Outer, QueryParams())
    t = plan.ticket(operation="echo.say", params={}, configs={})
    # `echo` is a plugin; fake, vault and storage have no `toft-<name>` distribution
    assert dict(t.plugin_versions) == {"echo": metadata.version("toft-echo")}


@dataclass(frozen=True, kw_only=True)
class TokenParams(Params):
    name: str
    tags: tuple[str, ...] = ()
    token: str | None = field(default=None, metadata={"internal": True})


def test_ticket_params_are_every_field_as_json_less_a_top_level_calls_internal_ones():
    params = TokenParams(name="a", tags=("x",), token="t")
    assert ticket_params(params, "query") == {"name": "a", "tags": ["x"], "token": "t"}
    assert ticket_params(params, None) == {"name": "a", "tags": ["x"]}


def test_call_of_names_every_param_defaults_too_as_json():
    assert call_of("fake", "storage.path", PathParams(tags=("b", "a"))) == Call(
        "fake", "storage.path", {"write": False, "tags": ["b", "a"]}
    )


# -- dispatch_for --------------------------------------------------------------------------


def test_dispatch_for_is_the_executors_module_only(tenant):
    d = make(tenant)
    refused = d.dispatch("fake.refuse")
    assert refused.status is Status.FAILED
    e = refused.errors[0]
    assert (e.code, e.category) == ("NOT_EXECUTOR", ErrorCategory.PERMISSION)
    assert "`exec`" in e.hint and "self.context.dispatch" in e.hint
    assert SEEN == []
    done = d.dispatch("exec.act")
    assert done.status is Status.SUCCESS and done.report == {"path": "/lake/t"}
    assert SEEN == [("storage.path", "fake")]  # it ran as the plugin


def test_not_executor_names_no_executor_when_there_is_none(tenant):
    d = Dispatcher(tenant, {}, NullRunStore())
    d.register(ModuleSpec("fake", ModuleConfig, (Refuser,)))
    d.register(STORAGE)
    e = d.dispatch("fake.refuse").errors[0]
    assert e.code == "NOT_EXECUTOR" and e.hint and "executor is" not in e.hint


def test_dispatch_for_takes_only_a_context_the_dispatcher_gave(tenant):
    d = make(tenant)
    forged = HandlerContext(d.tenant, ModuleConfig(), "exec", d)  # claims the executor's module
    res = forged.dispatch_for("fake", "storage.path", check=False)
    assert res.errors[0].code == "NOT_A_HANDLER_CONTEXT"
    assert SEEN == []


# -- the planner's contexts ----------------------------------------------------------------


def test_each_module_has_one_context_however_many_calls_are_planned(tenant):
    d = make(tenant)
    assert d._context("fake") is d._context("fake")
    e = error_of(lambda: d._context("fkae"))
    assert (e.code, e.category) == ("UNKNOWN_MODULE", ErrorCategory.NOT_FOUND)
    assert "Did you mean `fake`?" in e.hint


# -- an archived tenant --------------------------------------------------------------------


class Changes(Bare):
    """Changes something, in a runtime."""

    name = "chg.change"
    module = "chg"
    safety_tier = "S1"


def test_an_archived_tenant_plans_no_child_or_deferred_write_that_could_change_it(tenant):
    d = make(replace(tenant, archived=True))
    d.register(ModuleSpec("chg", ModuleConfig, (Changes,)))
    p = planner(d)
    for refused in (
        lambda: p.child("chg.change"),
        lambda: p.defer("storage.write_file", path="out"),
    ):
        e = error_of(refused)
        assert (e.code, e.category) == ("TENANT_ARCHIVED", ErrorCategory.PERMISSION)
        assert e.hint == "toft tenant unarchive acme"
    p.child("fake.query")  # an S0 child is still planned
    assert [c.operation for c in p.finish().children] == ["fake.query"]


# -- secrets -------------------------------------------------------------------------------


def test_no_secret_reaches_a_plan_its_repr_its_errors_or_run_history(tenant, store):
    d = make(tenant, store)
    p = planner(d, temp_scope="t1")
    plan = p.plan(Query, QueryParams(conn="prod"))
    ticket = plan.ticket(operation="fake.query", params={"conn": "prod"}, configs={})
    assert SECRET in ticket.to_bytes().decode()  # the job's answer: the ticket carries it
    shown = [repr(plan), repr(p), repr(ticket), repr(plan.answers), repr(plan.children)]
    assert not any(SECRET in text for text in shown)
    assert "answers=3" in repr(plan)
    assert SECRET not in repr(store.started_runs)  # what run history keeps of the questions
    assert [(r["operation"], r["caller"]) for r in store.started_runs] == [
        ("vault.resolve", "fake"),
        ("vault.secret", "fake"),
        ("storage.path", "fake"),
    ]
    e = error_of(lambda: p.ask("storage.raw"))
    assert SECRET not in f"{e} {e.hint} {e!r}"
