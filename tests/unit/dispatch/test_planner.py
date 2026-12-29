"""The planner: what main works out before a call runs in a runtime (features, answers,
children, deferred writes), the `plan()` hook, the ticket a plan builds, and `dispatch_for`.

The vault and storage here are fakes, registered through the Dispatcher like any module."""

from __future__ import annotations

import errno
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from importlib import metadata
from pathlib import PurePosixPath
from typing import ClassVar

import pytest

from toft.contracts import Call, ErrorCategory, Status, Ticket
from toft.core import names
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
    connector_schema_handler,
    ticket_params,
)
from toft.dispatch import planner as planner_module
from toft.dispatch.calls import explain_plan

SEEN: list[tuple[str, str | None]] = []  # (operation, the caller it saw)
# each profile's platform, as the fake vault resolves it
PLATFORMS = {"prod": "oracle", "other": "oracle", "lab": "mystery", "typo": "oracel", "num": 3}


@pytest.fixture(autouse=True)
def _reset():
    SEEN.clear()


# -- a fake vault --------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Holds(ModuleConfig):
    """The fake vault's and storage's config: the secret they give back (conftest's marker)."""

    secret: str = ""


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
    safety_tier = "S0"  # as the design's vault has it: hidden and child-only, but S0
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.caller))
        return Outcome(report={"secret": self.context.config.secret})


VAULT = ModuleSpec("vault", Holds, (Resolve, Secret))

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
        return Outcome(report={"head": self.context.config.secret.encode()})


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


STORAGE = ModuleSpec("storage", Holds, (PathOp, Raw, WriteFile, Keep))

# -- a plugin with runtime operations ------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class QueryParams(Params):
    conn: str | None = field(default=None, metadata={"complete": "profile"})
    sql: str = "select 1"


class RuntimeOp(Handler):
    """The base of every fake runtime operation here: planned, never run."""

    params_cls = QueryParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in a runtime
        raise AssertionError("planned, never run here")


class Bare(RuntimeOp):
    """A runtime operation with a profile param and no plan() hook."""

    name = "fake.bare"
    module = "fake"


class Query(RuntimeOp):
    """Asks storage for a path while it is planned."""

    name = "fake.query"
    module = "fake"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.ask("storage.path", tags=("b", "a"))


class Outer(RuntimeOp):
    """Plans a child and a feature of its own."""

    name = "fake.outer"
    module = "fake"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child("fake.query", conn="other")
        planner.feature("extra")


class WritesToo(RuntimeOp):
    """A runtime write that plans a main-side write of its own, and says how it was planned."""

    name = "fake.writes"
    module = "fake"
    safety_tier = "S1"
    planned_dry: ClassVar[list[bool]] = []

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        cls.planned_dry.append(planner.dry_run)
        planner.defer("storage.write_file", path="out/a.csv")


class MainOp(Handler):
    """Runs in main only."""

    name = "fake.mainop"
    module = "fake"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class AlsoChild(Handler):
    """Runs in main, and a runtime may run it too, as a job's planned child (ADR 0004)."""

    name = "lake.write"
    module = "lake"
    safety_tier = "S1"
    child_in_runtime = True

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.ask("storage.path", tags=("lake",))

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - planned only
        return Outcome()


class Refuser(Handler):
    """Tries to act for another module without being the executor's."""

    name = "fake.refuse"
    module = "fake"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch_for("vault", "storage.path")
        return Outcome()


class Lend(Handler):
    """Give back this module's own context (a test plans with it as an executor would)."""

    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(value=self.context)


class FakeLend(Lend):
    name = "fake.lend"
    module = "fake"


class OracleConfig(ConnectorConfig):
    pass


FAKE = ModuleSpec(
    "fake",
    ModuleConfig,
    (Bare, Query, Outer, MainOp, Refuser, FakeLend, WritesToo, connector_schema_handler("fake")),
    connector_configs={"oracle": OracleConfig},
)

LAKE = ModuleSpec("lake", ModuleConfig, (AlsoChild,))

# -- the executor's module -----------------------------------------------------------------


class Acts(Handler):
    """The executor's module acting for a plugin."""

    name = "exec.act"
    module = "exec"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        done = self.context.dispatch_for("fake", "storage.path")
        return Outcome(report={"path": str(done.report["path"])})


class ExecLend(Lend):
    name = "exec.lend"
    module = "exec"
    needs_tenant = False  # so a test can plan on a Dispatcher with no tenant too


EXEC = ModuleSpec("exec", ModuleConfig, (Acts, ExecLend), executor=lambda context: None)


def make(tenant, marker: str, store=None) -> Dispatcher:
    """A Dispatcher for `tenant` (in environment dev) with the fakes, whose vault and storage
    give back `marker` as the secret."""
    configs = {"vault": Holds(secret=marker), "storage": Holds(secret=marker)}
    tenant = replace(tenant, environment="dev") if tenant else None
    d = Dispatcher(tenant, configs, store or NullRunStore())
    for spec in (FAKE, VAULT, STORAGE, EXEC, LAKE):
        d.register(spec)
    return d


@pytest.fixture
def d(tenant, marker) -> Dispatcher:
    return make(tenant, marker)


def executor_context(d: Dispatcher) -> HandlerContext:
    """The executor's module's own context: the only one that may plan a call."""
    return d.dispatch("exec.lend").value


def planner(d: Dispatcher, module: str = "fake", **kw) -> Planner:
    """A planner for a call of `module`'s, as the executor makes one."""
    temp = kw.pop("temp_scope", None)
    return d.planner_for(executor_context(d), module, run_id="R1", temp_scope=temp, **kw)


def explainer(d: Dispatcher, module: str = "fake") -> Planner:
    return d.planner_for(executor_context(d), module, explain=True)


def ops(plan: Plan) -> list[str]:
    return [a.call.operation for a in plan.answers]


def error_of(call) -> HandlerError:
    with pytest.raises(HandlerError) as raised:
        call()
    assert raised.value.hint, f"{raised.value.code} has no hint"
    return raised.value


# -- the base feature and profile params ---------------------------------------------------


def test_a_runtime_operation_without_a_hook_gets_its_base_feature_and_its_profiles(d):
    plan = planner(d).plan(Bare, QueryParams(conn="prod"))
    assert plan.features == ("fake", "fake[oracle]")
    assert ops(plan) == ["vault.resolve", "vault.secret"]
    assert plan.children == () and plan.deferred == ()


def test_a_hook_runs_after_the_base_feature_and_the_profiles(d):
    plan = planner(d).plan(Query, QueryParams(conn="prod"))
    assert plan.features == ("fake", "fake[oracle]")
    assert ops(plan) == ["vault.resolve", "vault.secret", "storage.path"]


def test_a_dry_run_resolves_its_profiles_only_fetching_no_secret_and_no_feature(d, marker):
    """A dry run reads nothing through its profiles, so it needs neither their secrets nor
    their engines' drivers."""
    plan = planner(d, dry_run=True).plan(Bare, QueryParams(conn="prod"))
    assert plan.features == ("fake",) and ops(plan) == ["vault.resolve"]
    assert marker not in repr([dict(a.report) for a in plan.answers])
    assert ("vault.secret", "fake") not in SEEN


def test_a_profile_param_left_out_plans_no_profile(d):
    plan = planner(d).plan(Bare, QueryParams())
    assert plan.features == ("fake",) and plan.answers == ()
    assert SEEN == []


# -- profile -------------------------------------------------------------------------------


def test_profile_adds_the_owners_engine_feature_and_keeps_two_answers(d, marker):
    p = planner(d)
    report = p.profile("prod")
    assert report == {"platform": "oracle", "settings": {"host": "h"}}  # never the secret
    plan = p.finish()
    assert plan.features == ("fake[oracle]",)
    assert [(a.call.module, a.call.operation, dict(a.call.params)) for a in plan.answers] == [
        ("fake", "vault.resolve", {"name": "prod"}),
        ("fake", "vault.secret", {"name": "prod"}),
    ]
    assert dict(plan.answers[1].report) == {"secret": marker}  # the job gets it from the ticket
    # the runtime marks the secret one as a secret, so it never leaves the runtime in a result
    assert [a.secret for a in plan.answers] == [False, True]
    assert SEEN == [("vault.resolve", "fake"), ("vault.secret", "fake")]


def test_a_platform_no_plugin_owns_is_refused_before_the_secret_is_fetched(d):
    p = planner(d)
    e = error_of(lambda: p.profile("lab"))
    assert (e.code, e.category) == ("PROFILE_PLATFORM_UNOWNED", ErrorCategory.INVALID_INPUT)
    assert "'lab'" in e.message and "'mystery'" in e.message
    assert "oracle" in e.hint
    assert "Did you mean `oracle`?" in error_of(lambda: p.profile("typo")).hint
    e = error_of(lambda: p.profile("num"))
    assert e.message == "profile 'num' has a platform that is not text (int)"
    assert ("vault.secret", "fake") not in SEEN
    assert "vault.secret" not in ops(p.finish())


def test_a_profile_planned_twice_is_fetched_once(d):
    p = planner(d)
    assert p.profile("prod") == p.profile("prod")
    assert [op for op, _ in SEEN] == ["vault.resolve", "vault.secret"]
    assert ops(p.finish()) == ["vault.resolve", "vault.secret"]


def test_a_profile_two_modules_plan_is_fetched_once_and_answered_for_each(d, marker):
    """The job's grants are keyed by (module, operation, params): a child in another module
    that plans the same profile needs answers under its own module, or its vault calls in the
    runtime would not be granted."""

    class Hand(RuntimeOp):
        """Hands a profile's work to the fake plugin."""

        name = "other.hand"
        module = "other"

        @classmethod
        def plan(cls, params: Params, planner: Planner) -> None:
            planner.child("fake.bare", conn=params.conn)

    d.register(ModuleSpec("other", ModuleConfig, (Hand,)))
    plan = planner(d, "other").plan(Hand, QueryParams(conn="prod"))
    assert [(a.call.module, a.call.operation, dict(a.call.params)) for a in plan.answers] == [
        ("other", "vault.resolve", {"name": "prod"}),
        ("other", "vault.secret", {"name": "prod"}),
        ("fake", "vault.resolve", {"name": "prod"}),
        ("fake", "vault.secret", {"name": "prod"}),
    ]
    assert [dict(a.report) for a in plan.answers][1::2] == [{"secret": marker}] * 2
    assert [a.secret for a in plan.answers] == [False, True] * 2  # each module's is marked
    assert SEEN == [("vault.resolve", "other"), ("vault.secret", "other")]  # fetched once
    assert plan.features == ("other", "fake[oracle]", "fake")


# -- ask -----------------------------------------------------------------------------------


def test_ask_runs_a_read_now_as_the_plugins_module_and_keeps_its_report(d):
    plan = planner(d).plan(Query, QueryParams())
    assert SEEN == [("storage.path", "fake")]
    (answer,) = plan.answers
    assert answer.call.to_dict() == {
        "module": "fake",
        "operation": "storage.path",
        "params": {"write": False, "tags": ["b", "a"]},  # defaults too, as JSON
    }
    # kept as JSON values, as the runtime will see it: a path as text, a set sorted
    assert answer.to_dict()["report"] == {"path": "/lake/t", "kinds": ["a", "b"]}


def test_ask_returns_the_report_as_the_runtime_will_see_it(d):
    assert planner(d).ask("storage.path") == {"path": "/lake/t", "kinds": ["a", "b"]}


def test_a_question_a_plan_asked_before_has_the_answer_it_had(d):
    """So a plan sees one state of things, the one its job is told of, and asks once however
    many of its children ask the same. Another module's question is another."""
    asked = planner(d)
    first = asked.ask("storage.path", tags=["a", "b"])
    assert asked.ask("storage.path", write=False, tags=("a", "b")) == first  # the same params
    assert SEEN == [("storage.path", "fake")]
    assert asked.ask("storage.path", tags=["c"]) and len(SEEN) == 2
    assert len(asked.finish().answers) == 2
    planner(d).ask("storage.path", tags=["a", "b"])  # another plan looks again
    assert len(SEEN) == 3


def test_ask_refuses_an_operation_that_may_write(d):
    for p in (planner(d), planner(d, dry_run=True), explainer(d)):
        e = error_of(lambda p=p: p.ask("storage.write_file", path="x"))
        assert (e.code, e.category) == ("ASK_NOT_READ_ONLY", ErrorCategory.INVALID_INPUT)
        assert "S1" in e.message
        assert "planner.defer('storage.write_file'" in e.hint
        assert p.finish().answers == ()
    assert SEEN == []  # it never ran


class Peek(RuntimeOp):
    """A plan hook that asks for a profile's secret itself."""

    name = "fake.peek"
    module = "fake"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.ask("vault.secret", name="prod")


def test_ask_never_fetches_a_secret_only_profile_does(d, marker):
    """The design's `vault.secret` is S0, so its tier alone would let `ask` run it, in
    explain too."""
    explain = explainer(d)
    for p in (planner(d), planner(d, dry_run=True), explain):
        e = error_of(lambda p=p: p.ask("vault.secret", name="prod"))
        assert (e.code, e.category) == ("ASK_SECRET", ErrorCategory.PERMISSION)
        assert "planner.profile(name)" in e.hint
        assert error_of(lambda p=p: p.plan(Peek, QueryParams())).code == "ASK_SECRET"
        assert marker not in repr([dict(a.report) for a in p.finish().answers])
    assert SEEN == []  # it never ran


def test_ask_and_defer_refuse_a_runtime_operation(d):
    for p in (planner(d), planner(d, dry_run=True)):
        for verb in (p.ask, p.defer):
            e = error_of(lambda verb=verb: verb("fake.query"))
            assert e.code == "NOT_A_MAIN_OPERATION"
            assert "planner.child('fake.query'" in e.hint
        assert p.finish().answers == () and p.finish().deferred == ()


def test_an_answer_json_cannot_carry_is_not_json_naming_its_type_never_its_value(d, marker):
    e = error_of(lambda: planner(d).ask("storage.raw"))
    assert (e.code, e.category) == ("NOT_JSON", ErrorCategory.INVALID_INPUT)
    assert e.message == "the report of storage.raw: holds a bytes, which JSON cannot carry"
    assert marker not in f"{e.message} {e.hint}"


def test_planned_calls_raise_the_dispatchers_own_errors(d):
    p = planner(d)
    unknown = error_of(lambda: p.child("fake.qeury"))
    assert unknown.code == "UNKNOWN_OPERATION" and "fake.query" in unknown.hint
    assert error_of(lambda: p.ask("storage.path", bogus=1)).code == "INVALID_PARAMS"
    assert error_of(lambda: p.defer("storage.keep", nmae="a")).code == "INVALID_PARAMS"


# -- child ---------------------------------------------------------------------------------


def test_a_child_is_planned_too_and_its_features_and_answers_merged(d):
    plan = planner(d).plan(Outer, QueryParams())
    assert plan.features == ("fake", "fake[oracle]", "extra")
    assert [c.to_dict() for c in plan.children] == [
        {
            "module": "fake",
            "operation": "fake.query",
            "params": {"conn": "other", "sql": "select 1"},
        }
    ]
    assert ops(plan) == ["vault.resolve", "vault.secret", "storage.path"]


def test_a_child_in_another_module_asks_as_that_module(d):
    class Hand(RuntimeOp):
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


def test_child_refuses_an_operation_that_runs_in_main(d):
    e = error_of(lambda: planner(d).child("fake.mainop"))
    assert (e.code, e.category) == ("NOT_A_RUNTIME_OPERATION", ErrorCategory.INVALID_INPUT)
    assert "`ask`" in e.hint and "`defer`" in e.hint


def test_child_plans_a_main_operation_marked_child_in_runtime(d):
    """Dataset's lake reads and writes run in main, and a runtime with the dataset feature runs
    them as a job's planned children (ADR 0004): `child` plans one like a runtime operation."""
    p = planner(d)
    p.child("lake.write")
    plan = p.finish()
    assert [(c.module, c.operation) for c in plan.children] == [("fake", "lake.write")]
    assert "lake" in plan.features  # the runtime installs the marked operation's plugin
    assert [a.call.module for a in plan.answers] == ["lake"]  # its plan asked as its module


class Cyc(RuntimeOp):
    """A runtime operation of the `cyc` module that plans the children it names."""

    module = "cyc"
    plans: ClassVar[tuple[str, ...]] = ()  # the children it plans, in order

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        for operation in cls.plans:
            planner.child(operation)


class _Loop(Cyc):
    """Plans itself as its child."""

    name = "cyc.loop"
    plans = ("cyc.loop",)


class _Ping(Cyc):
    """Plans pong."""

    name = "cyc.ping"
    plans = ("cyc.pong",)


class _Pong(Cyc):
    """Plans ping."""

    name = "cyc.pong"
    plans = ("cyc.ping",)


class _Twice(Cyc):
    """Plans two children that each plan the same leaf."""

    name = "cyc.twice"
    plans = ("cyc.left", "cyc.right")


class _Left(Cyc):
    """Plans the leaf."""

    name = "cyc.left"
    plans = ("cyc.leaf",)


class _Right(Cyc):
    """Plans the leaf too."""

    name = "cyc.right"
    plans = ("cyc.leaf",)


class _Leaf(Cyc):
    """Plans nothing."""

    name = "cyc.leaf"


def cycles(d: Dispatcher) -> Dispatcher:
    d.register(ModuleSpec("cyc", ModuleConfig, (_Loop, _Ping, _Pong, _Twice, _Left, _Right, _Leaf)))
    return d


def test_a_child_that_loops_back_is_a_plan_cycle(d):
    d = cycles(d)
    e = error_of(lambda: planner(d, "cyc").plan(_Loop, QueryParams()))
    assert (e.code, e.category) == ("PLAN_CYCLE", ErrorCategory.INVALID_INPUT)
    assert "cyc.loop → cyc.loop" in e.hint
    e = error_of(lambda: planner(d, "cyc").plan(_Ping, QueryParams()))
    assert e.code == "PLAN_CYCLE" and "cyc.ping → cyc.pong → cyc.ping" in e.hint


def test_the_same_child_planned_by_two_siblings_is_fine(d):
    plan = planner(cycles(d), "cyc").plan(_Twice, QueryParams())
    # in planning order, depth first; the leaf they both plan is listed once
    assert [c.operation for c in plan.children] == ["cyc.left", "cyc.leaf", "cyc.right"]


# -- defer ---------------------------------------------------------------------------------


def test_each_defer_grants_one_write_and_allocates_new_ids(d):
    p = planner(d)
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


def test_defer_refuses_an_allocate_name_that_is_not_a_free_param(d):
    for p in (planner(d), planner(d, dry_run=True)):
        e = error_of(lambda p=p: p.defer("storage.keep", name="a", allocate=("idd",)))
        assert (e.code, e.category) == ("INVALID_ALLOCATE", ErrorCategory.INVALID_INPUT)
        assert "`idd`" in e.message
        assert "Did you mean `id`?" in e.hint and "name, id" in e.hint
        e = error_of(lambda p=p: p.defer("storage.keep", name="a", id="mine", allocate=("id",)))
        assert e.code == "INVALID_ALLOCATE" and "`id`" in e.message
        assert "mine" not in f"{e.message} {e.hint}"
        assert p.finish().deferred == ()


def test_path_under_grants_a_folder_for_storage_write_file_only(d):
    for p in (planner(d), planner(d, dry_run=True)):
        e = error_of(lambda p=p: p.defer("storage.keep", path_under="out", name="a"))
        assert (e.code, e.category) == ("PATH_UNDER_NOT_SUPPORTED", ErrorCategory.INVALID_INPUT)
        assert "storage.write_file" in e.hint
        assert p.finish().deferred == ()


@pytest.mark.parametrize("folder", ["", "orders", "orders/2026", "Orders 2026/a.b", "a\\b"])
def test_path_under_grants_a_relative_folder(d, folder):
    p = planner(d)
    p.defer("storage.write_file", path="x", path_under=folder)
    assert [g.path_under for g in p.finish().deferred] == [folder]


@pytest.mark.parametrize(
    "folder", ["../..", "a/../b", "/abs", "C:\\x", "C:x", "\\\\server\\share", "//server/share"]
)
def test_path_under_no_folder_grant_could_match_is_invalid_params(d, folder):
    p = planner(d)
    e = error_of(lambda: p.defer("storage.write_file", path="x", path_under=folder))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "path_under='orders/2026'" in e.hint and "no `..`" in e.hint
    assert folder not in f"{e.message} {e.hint}"
    assert p.finish().deferred == ()


@pytest.mark.parametrize(
    ("folder", "where"),
    [
        ("out/con", "2"),
        ("out./a", "1"),
        ("a/b /c", "2"),
        ("a/b?c", "2"),
        ("x" * 256, "1"),
        ("./a\\b./c", "2"),  # `\\` between names, `.` dropped: as storage reads it
        ("a/b\x00", "2"),
        ("a/CON.txt", "2"),
    ],
)
def test_path_under_holding_a_name_windows_would_change_is_invalid_name(d, folder, where):
    p = planner(d)
    e = error_of(lambda: p.defer("storage.write_file", path="x", path_under=folder))
    assert (e.code, e.category) == ("INVALID_NAME", ErrorCategory.INVALID_INPUT)
    assert e.message.startswith(f"folder name {where} in path_under ")
    assert names.WINDOWS_NAME_RULE in e.hint
    assert folder.split("/")[int(where) - 1] not in e.message
    assert p.finish().deferred == ()


def test_path_under_that_is_not_text_is_invalid_params(d):
    e = error_of(lambda: planner(d).defer("storage.write_file", path="x", path_under=3))
    assert e.code == "INVALID_PARAMS" and "(int)" in e.message


# -- dry run and explain -------------------------------------------------------------------


def test_a_dry_run_plan_holds_no_deferred_write_and_refuses_a_write_ask(d):
    p = planner(d, dry_run=True)
    ids = p.defer("storage.keep", name="a", allocate=("id",))
    assert set(ids) == {"id"} and ids["id"]  # its ids still, for a plan hook that needs them
    e = error_of(lambda: p.ask("storage.path", write=True))
    assert (e.code, e.category) == ("PLAN_WRITE_IN_DRY_RUN", ErrorCategory.INVALID_INPUT)
    assert "defer" in e.hint
    assert p.ask("storage.path")["path"] == "/lake/t"  # a read still runs
    assert p.finish().deferred == ()
    assert ("storage.keep", "fake") not in SEEN


def test_explain_plans_the_same_way_and_never_fetches_the_secret(d):
    p = explainer(d)
    assert p.profile("prod")["platform"] == "oracle"  # the profile is still resolved
    assert p.defer("storage.keep", name="a", allocate=("id",))["id"]
    assert error_of(lambda: p.ask("storage.path", write=True)).code == "PLAN_WRITE_IN_DRY_RUN"
    plan = p.plan(Query, QueryParams(conn="prod"))
    assert plan.features == ("fake[oracle]", "fake")
    assert ops(plan) == ["vault.resolve", "storage.path"] and plan.deferred == ()
    assert ("vault.secret", "fake") not in SEEN
    assert p.dry_run and p.explain


def test_explain_names_what_it_would_grant_and_grants_nothing(d, marker):
    p = explainer(d)
    p.profile("prod")
    p.profile("prod")  # planned twice, named once
    ids = p.defer("storage.keep", name="a", allocate=("id",))
    plan = p.finish()
    assert set(ids) == {"id"}  # the ids a plan hook needs, as in a dry run
    assert plan.deferred == () and [a.call.operation for a in plan.answers] == ["vault.resolve"]
    assert plan.profiles == ("prod",)
    assert [(c.module, c.operation, dict(c.params)) for c in plan.would_ask] == [
        ("fake", "vault.secret", {"name": "prod"})
    ]
    assert [g.call.operation for g in plan.would_defer] == ["storage.keep"]
    assert ("vault.secret", "fake") not in SEEN  # named, never fetched
    assert marker not in repr(plan)
    # a plan that may run names nothing it leaves out: it grants what it plans
    for real in (planner(d), planner(d, dry_run=True)):
        real.profile("prod")
        real.defer("storage.keep", name="a")
        done = real.finish()
        assert (done.would_ask, done.would_defer, done.profiles) == ((), (), ("prod",))


def test_explaining_a_dry_run_names_no_write_it_would_never_be_granted(d):
    p = d.planner_for(executor_context(d), "fake", dry_run=True, explain=True)
    p.profile("prod")
    ids = p.defer("storage.keep", name="a", allocate=("id",))
    plan = p.finish()
    assert set(ids) == {"id"} and (plan.deferred, plan.would_defer) == ((), ())
    assert [c.operation for c in plan.would_ask] == ["vault.secret"]  # a dry run asks still
    assert p.dry_run and p.explain  # it changes nothing either


def test_explain_plan_is_the_executor_modules_only(d):
    other = d.dispatch("fake.lend").value  # a plugin's own context
    e = error_of(lambda: explain_plan(other, "fake.query", {"conn": "prod"}))
    assert e.code == "NOT_EXECUTOR" and "exec" in e.hint
    e = error_of(lambda: explain_plan(other, "fake.mainop", {}))  # whatever it would explain
    assert e.code == "NOT_EXECUTOR"
    handler, plan = explain_plan(executor_context(d), "fake.query", {"conn": "prod"})
    assert handler is Query and plan is not None and plan.profiles == ("prod",)
    assert [c.operation for c in plan.would_ask] == ["vault.secret"]
    assert ("vault.secret", "fake") not in SEEN and ("storage.path", "fake") in SEEN
    assert explain_plan(executor_context(d), "fake.mainop", {}) == (MainOp, None)
    e = error_of(lambda: explain_plan(executor_context(d), "fake.query", {"sq": "x"}))
    assert e.code == "INVALID_PARAMS" and "`sq`" in e.message  # as a top-level call parses


class Snooper(RuntimeOp):
    """A plan hook that looks for a way to dispatch past the planner's verbs, then plans the
    children it names."""

    module = "other"
    then: ClassVar[tuple[str, ...]] = ()  # the children it plans
    found: ClassVar[list[tuple[str, object]]] = []  # (where, what it found), shared

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        Snooper.found.append(("module", planner.module))
        Snooper.found.append(("context", getattr(planner, "context", None)))
        for name in dir(planner):
            value = getattr(planner, name)
            if not name.startswith("_") and isinstance(value, HandlerContext | Dispatcher):
                Snooper.found.append((name, value))
        for operation in cls.then:
            planner.child(operation, conn=params.conn)


class Snoops(Snooper):
    name = "other.snoops"
    then = ("other.peeks", "fake.bare")


class Peeks(Snooper):
    name = "other.peeks"


def test_a_plan_hook_has_no_public_way_to_dispatch_so_explain_fetches_no_secret(d):
    """A plan hook has the planner's verbs only, as the design says: with the planner's
    context it could dispatch `vault.secret` itself, in explain too, past `ask`. A child's
    hook gets a planner of the same kind."""
    d.register(ModuleSpec("other", ModuleConfig, (Snoops, Peeks)))
    Snooper.found.clear()
    plan = explainer(d, "other").plan(Snoops, QueryParams(conn="prod"))
    assert Snooper.found == [("module", "other"), ("context", None)] * 2  # the call, its child
    assert ops(plan) == ["vault.resolve", "vault.resolve"]  # each module's answer, no secret
    assert [op for op, _ in SEEN] == ["vault.resolve"]


def test_a_child_keeps_its_parents_dry_run_so_its_writes_are_not_granted(d):
    """The design passes a dry run down instead of refusing an S1 child: a child's planner
    keeps its parent's, so the child is planned and none of its writes is granted (a child
    that would write anyway is refused by its own plan, DRY_RUN_CHILD_WRITES, ticket 31)."""
    WritesToo.planned_dry.clear()
    for p in (planner(d, dry_run=True), explainer(d)):
        p.child("fake.writes")
        plan = p.finish()
        assert [c.operation for c in plan.children] == ["fake.writes"]
        assert plan.deferred == ()
    assert WritesToo.planned_dry == [True, True]
    granted = planner(d)
    granted.child("fake.writes")  # not a dry run: the child's write is granted
    assert [g.call.operation for g in granted.finish().deferred] == ["storage.write_file"]


# -- use_runtime ---------------------------------------------------------------------------


def test_use_runtime_names_the_runtime_the_call_must_run_in(d):
    p = planner(d, temp_scope="t1")
    assert p.finish().runtime is None
    p.use_runtime("pipe-orders", made_for="01PIPELINE")
    plan = p.finish()
    assert (plan.runtime, plan.made_for) == ("pipe-orders", "01PIPELINE")
    assert plan.ticket(operation="fake.query", params={}, configs={}).runtime == "pipe-orders"


# -- the ticket ----------------------------------------------------------------------------


def test_a_plan_builds_a_ticket_with_what_it_planned(d):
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


def test_a_plan_with_no_temp_scope_or_no_tenant_builds_no_ticket(d, marker):
    """A job works in its call's temp scope, in a tenant: a ticket without either is never
    built (an explain plan has no temp scope; it is never a ticket)."""
    no_temp = planner(d).plan(Bare, QueryParams())
    assert no_temp.temp is None and no_temp.tenant == "acme"
    e = error_of(lambda: no_temp.ticket(operation="fake.bare", params={}, configs={}))
    assert (e.code, e.category) == ("TEMP_REQUIRED", ErrorCategory.INTERNAL)
    no_tenant = planner(make(None, marker), temp_scope="t1").plan(Bare, QueryParams())
    assert no_tenant.tenant is None and no_tenant.environment is None
    e = error_of(lambda: no_tenant.ticket(operation="fake.bare", params={}, configs={}))
    assert (e.code, e.category) == ("TENANT_REQUIRED", ErrorCategory.INVALID_INPUT)
    assert "toft --tenant NAME" in e.hint


def test_the_plan_time_is_mains_local_time_when_planning_started(d, monkeypatch):
    zone = timezone(timedelta(hours=-5))
    start = datetime(2020, 1, 1, 23, 59, 58, tzinfo=zone)
    clock = (start + timedelta(seconds=i) for i in range(100))  # it ticks past midnight
    context = executor_context(d)
    monkeypatch.setattr(planner_module, "_local_now", lambda: next(clock))
    p = d.planner_for(context, "fake", run_id="R1", temp_scope="t1")
    assert p.planned_at == start
    plan = p.plan(Outer, QueryParams())  # its child is planned at the same time
    assert plan.planned_at == start
    t = plan.ticket(operation="fake.outer", params={}, configs={})
    assert t.to_dict()["planned_at"] == "2020-01-01T23:59:58-05:00"  # main's offset, not UTC


def test_the_plan_time_has_mains_own_offset_by_default(d):
    when = planner(d).planned_at
    assert when.utcoffset() is not None
    assert when.utcoffset() == datetime.now().astimezone().utcoffset()


def test_a_ticket_names_mains_version_of_each_plugin_its_calls_name(d):
    plan = planner(d, temp_scope="t1").plan(Outer, QueryParams())
    t = plan.ticket(operation="echo.say", params={}, configs={})
    # `echo` is a plugin; fake, vault and storage have no `toft-<name>` distribution
    assert dict(t.plugin_versions) == {"echo": metadata.version("toft-echo")}


# -- the plugins a plan's answers and writes name -------------------------------------------


class Look(Handler):
    """A plugin's main-side read (`echo` has a `toft-echo` distribution, as a plugin has)."""

    name = "echo.look"
    module = "echo"
    params_cls = NameParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"name": request.params.name})


class Note(Handler):
    """A plugin's main-side write."""

    name = "echo.note"
    module = "echo"
    params_cls = NameParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - deferred only
        return Outcome()


class AsksEcho(RuntimeOp):
    """Reads with a plugin's operation and a managing module's, and names no feature."""

    name = "reader.asks"
    module = "reader"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.ask("echo.look", name="a")
        planner.ask("storage.path")


class NotesEcho(RuntimeOp):
    """Defers a plugin's write, and names no feature."""

    name = "reader.notes"
    module = "reader"
    safety_tier = "S1"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.defer("echo.note", name="a")


@pytest.fixture
def with_echo(d) -> Dispatcher:
    for spec in (
        ModuleSpec("echo", ModuleConfig, (Look, Note)),
        ModuleSpec("reader", ModuleConfig, (AsksEcho, NotesEcho)),
    ):
        d.register(spec)
    return d


def test_a_plugin_an_answer_names_is_a_feature_the_worker_needs_to_load_it(with_echo):
    """The worker loads every module the ticket's answers name: a runtime without the plugin
    fails PLUGIN_NOT_INSTALLED. A managing module (storage) comes with toft."""
    plan = planner(with_echo, "reader", temp_scope="t1").plan(AsksEcho, QueryParams())
    assert ops(plan) == ["echo.look", "storage.path"]
    assert plan.features == ("reader", "echo")
    t = plan.ticket(operation="reader.asks", params={}, configs={})
    assert t.features == ("reader", "echo")
    assert dict(t.plugin_versions) == {"echo": metadata.version("toft-echo")}


def test_a_plugin_a_deferred_write_names_is_a_feature_unless_nothing_is_granted(with_echo):
    plan = planner(with_echo, "reader").plan(NotesEcho, QueryParams())
    assert [g.call.operation for g in plan.deferred] == ["echo.note"]
    assert plan.features == ("reader", "echo")
    explained = explainer(with_echo, "reader").plan(NotesEcho, QueryParams())
    assert explained.features == ("reader", "echo")  # what the call would need
    dry = planner(with_echo, "reader", dry_run=True).plan(NotesEcho, QueryParams())
    assert (dry.deferred, dry.features) == ((), ("reader",))  # no write: the worker needs none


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


def test_dispatch_for_is_the_executors_module_only(d):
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


def test_dispatch_for_takes_only_a_context_the_dispatcher_gave(d):
    forged = HandlerContext(d.tenant, ModuleConfig(), "exec", d)  # claims the executor's module
    res = forged.dispatch_for("fake", "storage.path", check=False)
    assert res.errors[0].code == "NOT_A_HANDLER_CONTEXT"
    assert SEEN == []


# -- who may plan --------------------------------------------------------------------------


def test_only_the_executors_module_gets_a_planner(d):
    """Planning asks main's questions as the plugin, so only the executor may plan a call."""
    refused = error_of(lambda: d.planner_for(d.dispatch("fake.lend").value, "fake"))
    assert (refused.code, refused.category) == ("NOT_EXECUTOR", ErrorCategory.PERMISSION)
    assert "`exec`" in refused.hint
    forged = HandlerContext(d.tenant, ModuleConfig(), "exec", d)
    assert error_of(lambda: d.planner_for(forged, "fake")).code == "NOT_A_HANDLER_CONTEXT"
    unknown = error_of(lambda: d.planner_for(executor_context(d), "fkae"))
    assert (unknown.code, unknown.category) == ("UNKNOWN_MODULE", ErrorCategory.NOT_FOUND)
    assert "Did you mean `fake`?" in unknown.hint


def test_a_planner_asks_as_the_planned_modules_own_context(d):
    first, second = planner(d), planner(d)
    assert first.module == "fake"
    # the private context: one per module, however many calls are planned, its handlers' own
    assert first._context is second._context is d.dispatch("fake.lend").value


# -- an archived tenant --------------------------------------------------------------------


class Changes(RuntimeOp):
    """Changes something, in a runtime."""

    name = "chg.change"
    module = "chg"
    safety_tier = "S1"


def test_an_archived_tenant_plans_no_child_or_deferred_write_that_could_change_it(tenant, marker):
    d = make(replace(tenant, archived=True), marker)
    d.register(ModuleSpec("chg", ModuleConfig, (Changes,)))
    p = planner(d)
    for refused in (
        lambda: p.child("chg.change"),
        lambda: p.defer("storage.write_file", path="out"),
    ):
        e = error_of(refused)
        assert (e.code, e.category) == ("TENANT_ARCHIVED", ErrorCategory.PERMISSION)
        assert e.hint == "toft tenant unarchive acme"
    p.child("fake.query")  # an S0 child is still planned, and a profile (S0 reads)
    p.profile("prod")
    plan = p.finish()
    assert [c.operation for c in plan.children] == ["fake.query"]
    assert ops(plan) == ["storage.path", "vault.resolve", "vault.secret"]


# -- secrets -------------------------------------------------------------------------------


def test_a_plan_hook_that_breaks_is_unexpected_error_naming_its_type_only(d, marker):
    """A plugin's bug can hold a secret in its message, as a driver's can: the planner turns
    it into UNEXPECTED_ERROR as the Dispatcher does, whoever plans the call."""

    class Breaks(RuntimeOp):
        """A plan hook with a bug."""

        name = "brk.breaks"
        module = "brk"

        @classmethod
        def plan(cls, params: Params, planner: Planner) -> None:
            raise ValueError(f"cannot reach {marker}")

    class Hands(RuntimeOp):
        name = "brk.hands"
        module = "brk"

        @classmethod
        def plan(cls, params: Params, planner: Planner) -> None:
            planner.child("brk.breaks")

    d.register(ModuleSpec("brk", ModuleConfig, (Breaks, Hands)))
    for p, handler in ((planner(d, "brk"), Breaks), (planner(d, "brk"), Hands)):
        e = error_of(lambda p=p, handler=handler: p.plan(handler, QueryParams()))
        assert (e.code, e.category) == ("UNEXPECTED_ERROR", ErrorCategory.INTERNAL)
        assert e.message == "ValueError while planning brk.breaks"  # the child's own
        assert "plan() hook" in e.hint and "run id R1" in e.hint
        assert e.__cause__ is None and e.__suppress_context__
        assert marker not in f"{e} {e.hint} {e!r}"
    assert "run id" not in error_of(lambda: explainer(d, "brk").plan(Breaks, QueryParams())).hint


@pytest.mark.parametrize(
    ("number", "code"), [(errno.ENAMETOOLONG, "PATH_TOO_LONG"), (errno.ENOSPC, "DISK_FULL")]
)
def test_a_plan_hook_that_the_computer_refuses_something_says_so(d, number, code):
    class Looks(RuntimeOp):
        name = "deep.looks"
        module = "deep"

        @classmethod
        def plan(cls, params: Params, planner: Planner) -> None:
            raise OSError(number, "refused", "hunter2")

    d.register(ModuleSpec("deep", ModuleConfig, (Looks,)))
    e = error_of(lambda: planner(d, "deep").plan(Looks, QueryParams()))
    assert (e.code, e.category) == (code, ErrorCategory.RESOURCE)
    assert "deep.looks" in e.message and "hunter2" not in f"{e.message} {e.hint}"


def test_no_secret_reaches_a_plan_its_repr_its_errors_or_run_history(tenant, store, marker):
    d = make(tenant, marker, store)
    p = planner(d, temp_scope="t1")
    plan = p.plan(Query, QueryParams(conn="prod"))
    ticket = plan.ticket(operation="fake.query", params={"conn": "prod"}, configs={})
    assert marker in ticket.to_bytes().decode()  # the job's answer: the ticket carries it
    shown = [repr(plan), repr(p), repr(ticket), repr(plan.answers), repr(plan.children)]
    assert not any(marker in text for text in shown)
    assert "answers=3" in repr(plan)
    assert marker not in repr(store.started_runs)  # what run history keeps of the questions
    asked = [r for r in store.started_runs if r["operation"] != "exec.lend"]  # the questions
    assert [(r["operation"], r["caller"]) for r in asked] == [
        ("vault.resolve", "fake"),
        ("vault.secret", "fake"),
        ("storage.path", "fake"),
    ]
    e = error_of(lambda: p.ask("storage.raw"))
    assert marker not in f"{e} {e.hint} {e!r}"
