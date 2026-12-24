"""A runtime call through the whole ticket path, in this process: plan, ticket, stand-ins,
grants, effects and run history, as `toft.testing.inline_session` runs it.

The vault, storage and artifacts are toft's own; the vault keeps its secrets in a
`MemorySecrets`, and the profile `prod` is on the `lab` platform of a stand-in plugin."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import pytest

import toft_echo
from toft import modules
from toft.contracts import (
    Call,
    DeferredGrant,
    ErrorCategory,
    Issue,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core.classification import Classification
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import (
    Handler,
    ModuleSpec,
    Outcome,
    Request,
    apply_result,
    connector_schema_handler,
)
from toft.dispatch._inline import InlineExecutor
from toft.dispatch.calls import Temp
from toft.dispatch.executor import RuntimeCall
from toft.dispatch.files import FileTarget
from toft.session import Session
from toft.testing import (
    EXECUTOR_MODULE,
    MemorySecrets,
    add_profile,
    inline_session,
    plan_of,
    remove_folder_link,
    without_runtimes,
)
from toft.vault.configs import VaultConfig

done: list[str] = []


@pytest.fixture(autouse=True)
def _reset():
    done.clear()


# -- a platform owner ------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Lab(ConnectorConfig):
    port: int = 1


LABDB = ModuleSpec(
    "labdb", ModuleConfig, (connector_schema_handler("labdb"),), connector_configs={"lab": Lab}
)


# -- a test plugin, `sink` -------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class WordParams(Params):
    word: str


class Put(Handler):
    """Keep a word (a main-side write)."""

    name = "sink.put"
    module = "sink"
    params_cls = WordParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        if request.params.word == "bad":
            raise HandlerError(ErrorCategory.INVALID_INPUT, "BAD_WORD", "a bad word", "Drop it.")
        done.append(f"put {request.params.word}")
        word = request.params.word
        if word in ("half", "worse"):  # in part, or not at all: two errors and a warning
            status = Status.PARTIAL if word == "half" else Status.FAILED
            loud = word.upper()
            errors = (
                Issue(f"{loud}_PUT", "only half of it was kept", "Put it again."),
                Issue(f"{loud}_LOST", "the rest was lost", "Put it again."),
            )
            warned = (Issue(f"{loud}_WARNED", "it was slow", "Wait."),)
            return Outcome(status, {"word": word}, errors=errors, warnings=warned)
        if word == "quiet":  # in part, saying nothing more
            return Outcome(Status.PARTIAL, {"word": word})
        return Outcome(report={"word": word})


@dataclass(frozen=True, kw_only=True)
class WordsParams(Params):
    words: tuple[str, ...]  # a list in the ticket: the runtime gets a tuple back
    fail: bool = False  # fail after asking for the puts


class Fill(Handler):
    """Put each word after the call."""

    name = "sink.fill"
    module = "sink"
    params_cls = WordsParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        for word in params.words:
            planner.defer("sink.put", word=word)

    def on_handle(self, request: Request) -> Outcome:
        answers = [self.context.dispatch("sink.put", word=i).report for i in request.params.words]
        done.append("handled")
        if request.params.fail:
            raise HandlerError(ErrorCategory.INVALID_INPUT, "FILL_FAILED", "it failed", "Retry.")
        return Outcome(report={"deferred": [a["deferred"] for a in answers]})


class Push(Handler):
    """Defer a put, then try to hand it an in-process value."""

    name = "sink.push"
    module = "sink"
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.defer("sink.put", word="x")

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("sink.put", b"data", word="x")
        return Outcome()


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    name: str
    id: str | None = field(default=None, metadata={"internal": True})  # main allocates it


class Keep(Handler):
    """Keep a name under the id it was given (a main-side write)."""

    name = "sink.keep"
    module = "sink"
    params_cls = KeepParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        done.append(f"keep {request.params.name} {request.params.id}")
        return Outcome(report={"name": request.params.name, "id": request.params.id})


class Label(Handler):
    """Keep a name under an id main allocates while planning; pass an id of its own too."""

    name = "sink.label"
    module = "sink"
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.defer("sink.keep", name="a", allocate=("id",))

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=dict(self.context.dispatch("sink.keep", name="a", id="MINE").report))


class Twice(Handler):
    """Plan one put, then try it twice."""

    name = "sink.twice"
    module = "sink"
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.defer("sink.put", word="once")

    def on_handle(self, request: Request) -> Outcome:
        tries = [self.context.dispatch("sink.put", check=False, word="once") for _ in range(2)]
        return Outcome(report={"tries": [[(e.code, e.hint) for e in t.errors] for t in tries]})


@dataclass(frozen=True, kw_only=True)
class WhoParams(Params):
    tag: str = field(default="", metadata={"internal": True})  # only a calling module sets it
    token: str = field(default="", metadata={"secret": True})


class Who(Handler):
    """Say who called it, from inside the runtime."""

    name = "sink.who"
    module = "sink"
    params_cls = WhoParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("caller",)

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"caller": request.caller, "tag": request.params.tag})


@dataclass(frozen=True, kw_only=True)
class StampParams(Params):
    token: str = field(default="", metadata={"secret": True})


class Stamp(Handler):
    """Put a word and run a child, then report a value JSON cannot carry."""

    name = "sink.stamp"
    module = "sink"
    params_cls = StampParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.defer("sink.put", word="stamped")
        planner.child("sink.who", tag="stamp", token=params.token)

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("sink.put", word="stamped")
        self.context.dispatch("sink.who", tag="stamp", token=request.params.token)
        return Outcome(report={"at": datetime(2026, 12, 7, tzinfo=UTC)})


class Where(Handler):
    """Report the call's temp folder, as the job sees it, and that it is there."""

    name = "sink.where"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        temp = self.context.tenant.temp
        return Outcome(report={"temp": str(temp), "there": temp.is_dir()})


class Peek(Handler):
    """Try to open a catalog and the tenant's files from inside the runtime."""

    name = "sink.peek"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        codes = []
        for reach in (lambda: self.context.tenant.catalog_path("runs"), self._files):
            try:
                reach()
            except HandlerError as exc:
                codes.append(exc.code)
        return Outcome(report={"codes": codes})

    def _files(self) -> Path:
        return self.context.tenant.files_root


class Reach(Handler):
    """Try to reach past the ticket through the runtime's Dispatcher itself."""

    name = "sink.reach"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        d = self.context.dispatcher
        codes = {
            "top level": d.dispatch("storage.list").errors[0].code,
            "itself again": d.dispatch("sink.reach").errors[0].code,
            "as storage": d.dispatch_for(self.context, "storage", "storage.list").errors[0].code,
        }
        try:
            d.planner_for(self.context, "sink")
        except HandlerError as exc:
            codes["a planner"] = exc.code
        return Outcome(report=codes)


class AskOther(Handler):
    """Plan a read of one scope, then ask for another."""

    name = "sink.ask_other"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.ask("storage.path", scope="work")

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("storage.path", scope="work", relative="x")
        return Outcome()


BEFORE_USE: list[Callable[[], None]] = []


class Scratch(Handler):
    """Plan a write path into its own scope, then write a file through the path its answer
    holds."""

    name = "scratch.write"
    module = "scratch"
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        made = planner.path("scratch", "deep/x", write=True)
        assert (made.scope, made.relative, made.writable) == ("scratch", "deep/x", True)

    def on_handle(self, request: Request) -> Outcome:
        for step in BEFORE_USE:  # a test's change between the plan and the job's use
            step()
        res = self.context.dispatch("storage.path", scope="scratch", relative="deep/x", write=True)
        path = res.value
        path.mkdir(parents=True, exist_ok=True)
        (path / "a.txt").write_text("from the runtime", encoding="utf-8")
        return Outcome(
            report={
                "scope": path.scope,
                "relative": path.relative,
                "writable": path.writable,
                "report_path": res.report["path"],
                "os_path": str(path.os_path_to_read()),
            }
        )


class Borrow(Handler):
    """Ask for a read its own plan never declared (its caller's plan did, as the caller)."""

    name = "sink.borrow"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=dict(self.context.dispatch("storage.path", scope="work").report))


class Lend(Handler):
    """Plan a read of `work` as `boss`, and run `sink.borrow`, which asks for it."""

    name = "boss.lend"
    module = "boss"
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.ask("storage.path", scope="work")
        planner.child("sink.borrow")

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("sink.borrow", check=False)
        return Outcome(report={"codes": [e.code for e in res.errors]})


class Swap(Handler):
    """Plan a child with one tag, then run it with another."""

    name = "sink.swap"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.child("sink.who", tag="planned")

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("sink.who", check=False, tag="other")
        return Outcome(report={"codes": [e.code for e in res.errors]})


class Leak(Handler):
    """Read a profile's secret, write it to stderr, then fail quoting it."""

    name = "sink.leak"
    module = "sink"
    params_cls = toft_echo.params.ProfileParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        secret = self.context.dispatch("vault.secret", name=request.params.profile).report
        print(f"using {secret['secret']}", file=sys.stderr)
        raise ValueError(f"could not use {secret['secret']}")


class Relay(Handler):
    """Run a planned child in the runtime and pass its report on."""

    name = "sink.relay"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.child("sink.who", tag="relayed")

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=dict(self.context.dispatch("sink.who", tag="relayed").report))


class Forge(Handler):
    """Try to record runs as if a runtime had sent them, from a module that is not the
    executor's."""

    name = "sink.forge"
    module = "sink"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatcher.record_imported(self.context, request.run_id, ())
        return Outcome()


class Blurt(Handler):
    """Read a profile's secret, then fail quoting it."""

    name = "sink.blurt"
    module = "sink"
    params_cls = toft_echo.params.ProfileParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        secret = self.context.dispatch("vault.secret", name=request.params.profile).report
        message = f"cannot use {secret['secret']}"
        raise HandlerError(ErrorCategory.INVALID_INPUT, "CANNOT_USE", message, "Try another.")


class Spill(Handler):
    """Run a child that fails quoting a profile's secret, then warn and report quoting it."""

    name = "sink.spill"
    module = "sink"
    params_cls = toft_echo.params.ProfileParams
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.child("sink.blurt", profile=params.profile)

    def on_handle(self, request: Request) -> Outcome:
        profile = request.params.profile
        self.context.dispatch("sink.blurt", check=False, profile=profile)
        secret = self.context.dispatch("vault.secret", name=profile).report["secret"]
        saw = Issue("SAW", f"saw {secret}", "Look away.")
        return Outcome(report={"said": secret}, warnings=(saw,))


class Slip(Handler):
    """A read (S0) that plans a write."""

    name = "sink.slip"
    module = "sink"
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.defer("sink.put", word="slipped")

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=dict(self.context.dispatch("sink.put", word="slipped").report))


class Note(Handler):
    """Keep a word, a main-side write that says it is a read (S0)."""

    name = "sink.note"
    module = "sink"
    params_cls = WordParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        done.append(f"note {request.params.word}")
        return Outcome()


class Change(Handler):
    """A read (S0) whose plan names a change in the way `word` says, none of an S1 operation."""

    name = "sink.change"
    module = "sink"
    params_cls = WordParams
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        match params.word:
            case "defer":
                planner.defer("sink.note", word="changed")
            case "path":
                planner.ask("storage.path", scope="work", relative="a.csv", write=True)
            case "download":  # a dry run grants nothing, and is still told
                target = FileTarget(to_scope="work", dry_run=True)
                planner.download_targets(target, classification=Classification.INTERNAL)

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Sneaky(Handler):
    """Put a word its plan never deferred."""

    name = "sink.sneaky"
    module = "sink"
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.defer("sink.put", word="planned")

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("sink.put", word="planned")
        self.context.dispatch("sink.put", word="evil")  # granted only in a widened ticket
        return Outcome()


SINK = ModuleSpec(
    "sink",
    ModuleConfig,
    (Put, Fill, Push, Keep, Label, Twice, Who, Stamp, Where, Peek, Reach, AskOther, Borrow, Swap)
    + (Leak, Sneaky, Relay, Forge, Blurt, Spill, Slip, Note, Change),
)
BOSS = ModuleSpec("boss", ModuleConfig, (Lend,))
SCRATCH = ModuleSpec("scratch", ModuleConfig, (Scratch,), owns_scope=True)
ALL = (toft_echo.MODULE, LABDB, SINK, BOSS)


@pytest.fixture
def s(marker) -> Iterator[Session]:
    with inline_session(modules=ALL) as session:
        session.dispatch("storage.create", scope="work").raise_for_error()
        add_profile(session, "prod", "lab", secret=marker)
        yield session


def runs(operation: str | None = None) -> list[dict[str, Any]]:
    """The runs tenant `t` recorded, oldest first, read with sqlite3 itself."""
    path = toft_home() / "tenants" / "t" / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute("SELECT * FROM runs ORDER BY started_at, id")]
    return [r for r in rows if operation is None or r["operation"] == operation]


def every_byte_under_toft_home() -> bytes:
    return b"".join(p.read_bytes() for p in sorted(toft_home().rglob("*")) if p.is_file())


def failed(res) -> Any:
    assert res.status is Status.FAILED, res
    return res.errors[0]


# -- inline_session ------------------------------------------------------------------------------


def test_an_echo_call_runs_inline_and_records_one_run_carrying_the_session():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        res = s.dispatch("echo.say", text="hi")
        token = s.token
    assert res.ok and dict(res.report) == {"text": "hi"}  # no runtime named
    (run,) = runs("echo.say")
    assert (run["id"], run["status"], run["session_id"]) == (res.run_id, "success", token)
    assert run["tenant"] == "t" and run["parent_run_id"] is None


def test_inline_session_makes_its_tenant_once_and_takes_an_environment():
    with inline_session("acme", modules=(toft_echo.MODULE,), environment="dev") as s:
        assert (s.context.name, s.context.environment) == ("acme", "dev")
    with inline_session("acme", modules=(toft_echo.MODULE,)) as s:  # it is there now
        assert s.dispatch("echo.say", text="again").ok


def test_inline_session_refuses_another_module_under_a_listed_name():
    other = ModuleSpec("storage", ModuleConfig, ())
    with pytest.raises(HandlerError) as e:
        inline_session(modules=(other,))
    assert e.value.code == "MODULE_EXISTS" and "storage" in e.value.hint
    assert not (toft_home() / "tenants.sqlite").exists()  # refused before the tenant
    managing = modules.MODULES[0]
    with inline_session(modules=(managing, toft_echo.MODULE)) as s:  # its own: once
        assert s.dispatch("echo.say", text="x").ok


def test_inline_session_explains_a_call_as_runtimes_explain_does_without_a_runtime():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        got = s.dispatch("runtimes.explain", operation="echo.register", params={"name": "x"})
        main_side = s.dispatch("runtimes.explain", operation="artifacts.find")
    assert got.ok and got.report["runs_in"] == "runtime" and "runtime" not in got.report
    assert got.report["writes"] == ["artifacts.register"] and got.report["features"] == ["echo"]
    assert main_side.ok and main_side.report["runs_in"] == "main"
    assert runs("echo.register") == []  # planned only: it never ran


def test_plan_of_gives_the_plan_the_inline_executor_would_run():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        plan = plan_of(s, "echo.register", name="x")
        nested = plan_of(s, "echo.nested", text="hi")
        dry = plan_of(s, "echo.register", name="x", dry_run=True)
    (write,) = plan.deferred
    assert write.call.operation == "artifacts.register"
    assert (write.call.params["type"], write.call.params["name"]) == ("echo", "x")
    assert [c.operation for c in nested.children] == ["echo.say"]
    assert dry.deferred == ()  # a dry run is granted no write


def test_without_runtimes_leaves_room_for_a_stand_in():
    kept = without_runtimes(modules.MODULES)
    assert [m.name for m in kept] == [m.name for m in modules.MODULES if m.name != "runtimes"]
    assert "runtimes" in [m.name for m in modules.MODULES] and EXECUTOR_MODULE == "runtimes"


def test_each_inline_call_gets_its_own_temp_scope_and_gives_it_back(s):
    first, second = (s.dispatch("sink.where").raise_for_error() for _ in range(2))
    assert first.report["there"] and second.report["there"]
    assert first.report["temp"] != second.report["temp"]
    for res in (first, second):
        assert not Path(res.report["temp"]).exists()
        assert res.warnings == ()
    assert s.dispatch("storage.list", kind="temp").report.get("scopes", []) == []


def test_a_read_at_the_personal_level_runs_with_its_temp_in_the_sessions_tenant(s):
    res = s.personal.dispatch("sink.where").raise_for_error()
    temp = Path(res.report["temp"])
    assert res.report["there"] and not temp.exists()  # made, then given back
    assert temp.is_relative_to(toft_home() / "tenants" / "t" / "temp")  # never in personal's
    assert not (toft_home() / "tenants" / "personal" / "temp" / "scopes").exists()
    (run,) = runs("sink.where")
    assert (run["tenant"], run["level"]) == ("personal", "personal")


def test_a_write_at_the_personal_level_stays_personal_read_only(s):
    e = failed(s.personal.dispatch("sink.slip"))
    assert e.code == "PERSONAL_READ_ONLY" and "sink.put" in e.message
    assert done == []


@pytest.mark.parametrize(
    ("change", "refused"),
    [("defer", "sink.note"), ("path", "storage.path"), ("download", "storage.write_file")],
)
def test_a_change_planned_at_the_personal_level_is_refused_whatever_its_tier(s, change, refused):
    here = s.dispatch("sink.change", word=change).errors  # in the tenant, its own rules decide
    assert [e.code for e in here] == (["SCOPE_OWNED"] if change == "path" else [])
    e = failed(s.personal.dispatch("sink.change", word=change))
    assert e.code == "PERSONAL_READ_ONLY" and refused in e.message
    assert done == []


# -- refusals inside a ticket ---------------------------------------------------------------


@pytest.mark.parametrize("operation", ["storage.list", "nope.op", "sink.put"])
def test_an_unplanned_call_is_not_granted_and_says_which_plan_declares_it(s, operation):
    e = failed(s.dispatch("echo.sneak", operation=operation))
    assert (e.code, e.category) == ("NOT_GRANTED", ErrorCategory.PERMISSION)
    assert f"`{operation}`" in e.hint and "`echo`'s plan()" in e.hint
    assert not done


def test_a_planned_read_asked_with_other_params_is_not_granted(s):
    e = failed(s.dispatch("sink.ask_other"))
    assert e.code == "NOT_GRANTED" and "params must match the planned call" in e.hint


def test_a_planned_child_run_with_other_params_is_not_granted(s):
    res = s.dispatch("sink.swap").raise_for_error()
    assert res.report["codes"] == ["NOT_GRANTED"]
    assert runs("sink.who") == []  # refused before it ran


def test_a_nested_call_cannot_use_its_callers_grants(s):
    """`boss` planned a read of `work`; its child `sink.borrow` asks for the same read as
    `sink`, which no plan granted: grants belong to the module that planned them."""
    res = s.dispatch("boss.lend").raise_for_error()
    assert res.report["codes"] == ["NOT_GRANTED"]


def test_a_job_cannot_reach_past_its_ticket_through_its_own_dispatcher(s):
    res = s.dispatch("sink.reach").raise_for_error()
    assert dict(res.report) == {
        "top level": "NOT_GRANTED",
        "itself again": "NOT_GRANTED",  # a ticket runs once
        "as storage": "NOT_EXECUTOR",
        "a planner": "NOT_EXECUTOR",
    }


def test_inside_a_ticket_the_tenant_opens_no_catalog_and_no_files(s):
    res = s.dispatch("sink.peek").raise_for_error()
    assert res.report["codes"] == ["NOT_GRANTED", "NOT_GRANTED"]


# -- children, answers and deferred writes -------------------------------------------------


def test_a_granted_child_runs_in_the_same_ticket_and_is_recorded_under_its_parent(s):
    res = s.dispatch("echo.nested", text="hi").raise_for_error()
    assert dict(res.report) == {"said": "hi"}
    (parent,) = runs("echo.nested")
    (child,) = runs("echo.say")
    assert (child["parent_run_id"], child["caller"]) == (parent["id"], "echo")
    assert (child["status"], child["session_id"]) == ("success", parent["session_id"])


def test_a_planned_read_returns_mains_stored_report_exactly(s):
    asked = s.dispatch("echo.ask_path", scope="work").raise_for_error()
    direct = s.dispatch("storage.path", scope="work").raise_for_error()
    assert dict(asked.report) == dict(direct.report)
    # main recorded the question once, while planning; the answer inside is no run
    assert len(runs("storage.path")) == 2  # the planning ask, then the direct call


def test_a_planned_path_comes_back_as_a_scoped_path_the_runtime_writes_through():
    """A runtime's storage.path answer is a ScopedPath (as in main), the folder main's answer
    names: the runtime reaches the granted scope through it, never by building a path."""
    with inline_session(modules=(SCRATCH,)) as s:
        got = s.dispatch("scratch.write").raise_for_error().report
        assert (got["scope"], got["relative"], got["writable"]) == ("scratch", "deep/x", True)
        assert got["os_path"] == got["report_path"]
        made = s.dispatch("storage.path", scope="scratch").raise_for_error().report["path"]
        written = Path(made) / "deep" / "x" / "a.txt"
        assert written.read_text(encoding="utf-8") == "from the runtime"


def test_a_job_s_path_is_refused_when_its_scope_folder_became_a_link_after_the_plan(
    link, link_kind, tmp_path, monkeypatch
):
    """The design: a link that leads out of the scope's folder, whenever it was made, is
    PATH_OUTSIDE_SCOPE at the use it would redirect. The job's path keeps the folder's real
    place as storage found it while planning, so a swap made since is refused, as in main."""
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    with inline_session(modules=(SCRATCH,)) as s:
        s.dispatch("scratch.write").raise_for_error()  # made the scope's folder
        made = s.dispatch("storage.path", scope="scratch").raise_for_error().report["path"]
        folder = Path(made)
        moved = folder.with_name("scratch-moved")

        def swap() -> None:
            folder.rename(moved)
            link(folder, outside, link_kind)

        monkeypatch.setattr(sys.modules[__name__], "BEFORE_USE", [swap])
        try:
            res = s.dispatch("scratch.write")
        finally:
            remove_folder_link(folder)
            moved.rename(folder)
    assert res.errors[0].code == "PATH_OUTSIDE_SCOPE", res.errors
    assert list(outside.iterdir()) == []


def test_a_deferred_write_returns_at_once_and_main_applies_it_after_the_call(s):
    res = s.dispatch("echo.register", name="a").raise_for_error()
    (applied,) = res.report["effects"]
    assert res.report["deferred"] is True
    assert (applied["type"], applied["name"]) == ("echo", "a")
    assert res.artifacts == (applied["id"],)
    got = s.dispatch("artifacts.get", id=applied["id"]).raise_for_error().report
    assert (got["module"], got["name"]) == ("echo", "a")
    # applied in main, once; the stand-in is no run (storage registered `work` itself)
    (register,) = [r for r in runs("artifacts.register") if r["caller"] == "echo"]
    (call,) = runs("echo.register")
    assert register["parent_run_id"] == call["id"]


def test_a_deferred_write_returns_mains_allocated_ids_and_main_applies_it_with_them(s):
    """The job passes an id of its own; main's allocated one wins, there and when applied."""
    res = s.dispatch("sink.label").raise_for_error()
    allocated = res.report["id"]
    assert res.report["deferred"] is True and allocated not in ("", "MINE")
    assert res.report["effects"] == [{"name": "a", "id": allocated}]
    assert done == [f"keep a {allocated}"]


def test_a_used_grant_allows_no_second_write(s):
    res = s.dispatch("sink.twice").raise_for_error()
    first, second = res.report["tries"]
    assert first == [] and second[0][0] == "NOT_GRANTED" and "already used" in second[0][1]
    assert done == ["put once"]


def test_a_deferred_write_with_an_in_process_value_is_not_deferrable(s):
    e = failed(s.dispatch("sink.push"))
    assert e.code == "VALUE_NOT_DEFERRABLE" and "staged" in e.hint
    assert done == []


# -- effects ---------------------------------------------------------------------------------


def test_effects_are_applied_in_order_and_their_reports_kept_in_order(s):
    res = s.dispatch("sink.fill", words=["a", "b", "c"]).raise_for_error()
    assert done == ["handled", "put a", "put b", "put c"]  # after the call, in order
    assert res.report["effects"] == [{"word": "a"}, {"word": "b"}, {"word": "c"}]
    assert res.report["deferred"] == [True, True, True]


def test_a_failed_effect_makes_the_call_partial_and_skips_the_rest(s):
    res = s.dispatch("sink.fill", words=["a", "bad", "c", "d"])
    assert res.status is Status.PARTIAL
    (e,) = res.errors
    assert (e.code, e.hint) == ("BAD_WORD", "Drop it.")
    (skipped,) = [w for w in res.warnings if w.code == "EFFECTS_SKIPPED"]
    assert skipped.message.startswith("2 later effect(s)")
    assert done == ["handled", "put a"]
    assert res.report["effects"] == [{"word": "a"}]


def test_a_failed_effect_keeps_every_error_and_warning_it_gave(s):
    res = s.dispatch("sink.fill", words=["a", "worse", "c"])
    assert res.status is Status.PARTIAL
    assert [e.code for e in res.errors] == ["WORSE_PUT", "WORSE_LOST"]
    assert [w.code for w in res.warnings] == ["WORSE_WARNED", "EFFECTS_SKIPPED"]
    assert done == ["handled", "put a", "put worse"]
    assert res.report["effects"] == [{"word": "a"}]


def test_an_effect_applied_in_part_stops_the_rest_and_keeps_all_its_issues(s):
    res = s.dispatch("sink.fill", words=["a", "half", "c", "d"])
    assert res.status is Status.PARTIAL
    assert [e.code for e in res.errors] == ["HALF_PUT", "HALF_LOST"]
    assert [w.code for w in res.warnings] == ["HALF_WARNED", "EFFECTS_SKIPPED"]
    assert res.warnings[-1].message.startswith("2 later effect(s)")
    assert done == ["handled", "put a", "put half"]  # the rest may depend on it
    assert res.report["effects"] == [{"word": "a"}, {"word": "half"}]  # applied, in part


def test_an_effect_that_says_partial_and_nothing_more_still_makes_the_call_partial(s):
    res = s.dispatch("sink.fill", words=["quiet", "b"])
    assert res.status is Status.PARTIAL and res.errors == ()
    assert done == ["handled", "put quiet"]


def test_child_runs_keep_the_runtimes_times_and_are_recorded_before_the_effects(s):
    s.dispatch("sink.stamp")
    (call,) = runs("sink.stamp")
    (child,) = runs("sink.who")
    (effect,) = runs("sink.put")
    assert call["started_at"] <= child["started_at"] <= child["finished_at"]
    assert child["finished_at"] <= effect["started_at"] <= effect["finished_at"]
    assert [r["operation"] for r in runs()][-3:] == ["sink.stamp", "sink.who", "sink.put"]


def test_a_module_that_is_not_the_executor_cannot_record_a_runtimes_runs(s):
    e = failed(s.dispatch("sink.forge"))
    assert (e.code, e.category) == ("NOT_EXECUTOR", ErrorCategory.PERMISSION)


def test_a_failed_call_still_gets_the_effects_it_asked_for(s):
    res = s.dispatch("sink.fill", words=["a", "b"], fail=True)
    assert res.status is Status.FAILED and res.errors[0].code == "FILL_FAILED"
    assert done == ["handled", "put a", "put b"]
    assert res.report["effects"] == [{"word": "a"}, {"word": "b"}]


def test_a_report_json_cannot_carry_fails_but_effects_and_child_runs_still_apply(s, marker):
    res = s.dispatch("sink.stamp", token=marker)
    e = failed(res)
    assert e.code == "NOT_JSON"
    assert e.message.startswith("the report of sink.stamp:") and "datetime" in e.message
    assert done == ["put stamped"]
    (call,) = runs("sink.stamp")
    (child,) = runs("sink.who")
    assert (child["parent_run_id"], child["caller"], child["status"]) == (
        call["id"],
        "sink",
        "success",
    )
    assert marker not in child["params_json"] and "<redacted>" in child["params_json"]


# -- tampering -------------------------------------------------------------------------------


class Tampering(InlineExecutor):
    """An inline executor whose "runtime" gets a ticket other than the one main planned, sends
    back a result for another call or runs it does not write, or whose result is applied
    twice, or in another call."""

    how = "widen"
    said = ""
    last: ClassVar[tuple[Ticket, RuntimeResult] | None] = None  # main's ticket, its result

    def _run(self, call: RuntimeCall, temp: Temp) -> Outcome:
        if self.how == "stale" and Tampering.last is not None:
            return apply_result(self.context, *Tampering.last)  # the last call's envelope
        outcome = super()._run(call, temp)
        if self.how == "twice":
            apply_result(self.context, *Tampering.last)  # the same envelope again
        return outcome

    def send(self, ticket: Ticket, value: Any) -> tuple[RuntimeResult, Any]:
        if self.how == "widen":  # one more write granted on the way to the runtime
            extra = DeferredGrant(Call("sink", "sink.put", {"word": "evil"}))
            wider = dataclasses.replace(ticket, deferred=(*ticket.deferred, extra))
            result, value = super().send(wider, value)
        else:
            result, value = super().send(ticket, value)
        result = self.tampered(result)
        Tampering.last = (ticket, result)
        return result, value

    def tampered(self, result: RuntimeResult) -> RuntimeResult:
        if self.how == "other ticket":
            return dataclasses.replace(result, ticket_id="T-OTHER")
        if self.how == "other run":
            outcome = dataclasses.replace(result.outcome, run_id="R-OTHER")
            return dataclasses.replace(result, outcome=outcome)
        changes = {
            "clock": {
                "started_at": "2000-01-01T00:00:00.000+00:00",
                "finished_at": "2100-01-01T00:00:00.000+00:00",
            },
            "not text": {"operation": 3},
            "other result": {"result": {"run_id": "R-OTHER"}},
            "no time": {"started_at": "yesterday"},
            "no name": {"params": {"profile": "prod", self.said: 1}},
        }.get(self.how)
        if changes is None:
            return result
        runs = []
        for run in result.child_runs:
            changed = {**run, **changes}
            if "result" in changes:
                changed["result"] = {**run["result"], **changes["result"]}
            runs.append(changed)
        return dataclasses.replace(result, child_runs=tuple(runs))


@pytest.fixture
def tampered(create, monkeypatch, marker) -> Iterator[Session]:
    monkeypatch.setattr(Tampering, "last", None)
    create("t")
    specs = (*without_runtimes(modules.MODULES), SINK, LABDB)  # the stand-in replaces it
    runtimes = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (), executor=lambda c: Tampering(c))
    configs = {"vault": VaultConfig(secret_store=MemorySecrets())}
    with Session("t", configs=configs, specs=(*specs, runtimes)) as session:
        add_profile(session, "prod", "lab", secret=marker)
        yield session


def test_main_applies_only_what_the_ticket_it_planned_allows(tampered):
    res = tampered.dispatch("sink.sneaky")
    assert res.status is Status.PARTIAL
    (e,) = res.errors
    assert e.code == "NOT_GRANTED" and "`sink.put`" in e.hint
    assert done == ["put planned"]  # the write the runtime was wrongly granted never ran


@pytest.mark.parametrize("how", ["other ticket", "other run"])
def test_a_result_for_another_ticket_or_call_is_ticket_mismatch(tampered, monkeypatch, how):
    monkeypatch.setattr(Tampering, "how", how)
    e = failed(tampered.dispatch("sink.fill", words=["a"]))
    assert (e.code, e.category) == ("TICKET_MISMATCH", ErrorCategory.PERMISSION)
    assert done == ["handled"]  # nothing of it applied


def test_a_result_applied_twice_is_refused_and_its_effects_run_once(tampered, monkeypatch):
    monkeypatch.setattr(Tampering, "how", "twice")
    e = failed(tampered.dispatch("sink.fill", words=["a"]))
    assert (e.code, e.category) == ("RESULT_APPLIED", ErrorCategory.PERMISSION)
    assert "applied once" in e.hint
    assert done == ["handled", "put a"]


def test_a_result_applied_in_another_call_is_ticket_mismatch(tampered, monkeypatch):
    monkeypatch.setattr(Tampering, "how", "stale")
    tampered.dispatch("sink.fill", words=["a"]).raise_for_error()
    e = failed(tampered.dispatch("sink.fill", words=["b"]))
    assert (e.code, e.category) == ("TICKET_MISMATCH", ErrorCategory.PERMISSION)
    assert done == ["handled", "put a"]  # neither b nor a second a


def test_child_run_times_outside_the_calls_window_are_clamped_to_it(tampered, monkeypatch):
    monkeypatch.setattr(Tampering, "how", "clock")
    tampered.dispatch("sink.relay").raise_for_error()
    (call,) = runs("sink.relay")
    (child,) = runs("sink.who")
    assert child["started_at"] == call["started_at"]  # 2000: before the call, so its start
    assert child["started_at"] <= child["finished_at"] <= call["finished_at"]  # 2100: not yet


@pytest.mark.parametrize("how", ["not text", "other result", "no time"])
def test_a_run_the_runtime_sent_malformed_is_not_recorded_and_says_why(tampered, monkeypatch, how):
    monkeypatch.setattr(Tampering, "how", how)
    res = tampered.dispatch("sink.relay").raise_for_error()
    (w,) = [w for w in res.warnings if w.code == "RUN_RECORD_INVALID"]
    assert "toft's worker" in w.hint and "disk" not in w.hint
    assert runs("sink.who") == []


# -- secrets --------------------------------------------------------------------------------


def test_what_a_runtime_calls_a_param_is_kept_only_if_the_operation_has_one(
    tampered, monkeypatch, marker
):
    """The names of an operation's own params are never scrubbed; main goes by its own list."""
    monkeypatch.setattr(Tampering, "how", "no name")
    monkeypatch.setattr(Tampering, "said", marker)
    tampered.dispatch("sink.spill", profile="prod").raise_for_error()
    (child,) = runs("sink.blurt")
    assert json.loads(child["params_json"]) == {"profile": "prod", "<redacted>": 1}


def test_no_part_of_the_envelope_holds_a_secret_the_job_read(tampered, marker):
    res = tampered.dispatch("sink.spill", profile="prod").raise_for_error()
    _, sent = Tampering.last
    assert marker.encode() not in sent.to_bytes()
    (child,) = sent.child_runs
    assert child["status"] == "failed"
    assert child["result"]["errors"][0]["message"] == "cannot use <redacted>"
    assert sent.outcome.report["said"] == "<redacted>"
    assert [w.message for w in sent.outcome.warnings] == ["saw <redacted>"]
    assert marker not in repr(res.to_dict())  # main scrubs again, as a backstop
    tampered.close()
    assert marker.encode() not in every_byte_under_toft_home()


def test_a_profiles_secret_reaches_the_job_and_nothing_else(s, marker):
    res = s.dispatch("echo.secret", profile="prod").raise_for_error()
    assert dict(res.report) == {"length": len(marker)}
    leak = s.dispatch("sink.leak", profile="prod")
    e = failed(leak)
    assert (e.code, e.message) == ("UNEXPECTED_ERROR", "ValueError in sink.leak")
    for result in (res, leak):
        assert marker not in repr(result) + str(result.to_dict())
    # what the job wrote to stderr is the call's log in main, redacted
    log = s.dispatch("runs.log", run_id=leak.run_id).raise_for_error().report["log"]
    assert log == "using <redacted>\n"
    s.close()
    data = every_byte_under_toft_home()
    assert marker.encode() not in data and marker.encode("utf-16-le") not in data
