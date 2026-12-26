"""The way from a call in a tenant's session into personal (`TenantGateway`): operations
run in one session of personal's own and recorded in both, for the tenants module alone."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ErrorCategory, ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.tenant import TenantCatalog, toft_home
from toft.dispatch import Handler, HandlerContext, ModuleSpec, Outcome, Request
from toft.dispatch.handler import AtLevel
from toft.runs import MODULE as RUNS
from toft.session import Session, TenantCommands, init
from toft.testing import failed, ok, tenant_command

from .conftest import MANAGING, PROBE, NotesCatalog


@dataclass(frozen=True, kw_only=True)
class AcrossParams(Params):
    operation: str = field(metadata={"help": "What to run there."})
    params: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})
    level: str = field(default="personal", metadata={"help": "Where."})
    how: str = field(default="", metadata={"help": "`thread`, `transaction` or `tally`."})
    times: int = field(default=1, metadata={"help": "How often."})
    dry_run: bool = field(default=False, metadata={"help": "Only ask."})


class Across(Handler):
    """Run one operation at another level."""

    name = "tenant.across"
    module = "tenant"
    safety_tier = "S1"
    params_cls = AcrossParams
    changes_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        got: list[ExecutionResult] = []
        if p.how.startswith("tally"):
            return self._tally(p)

        def run(there: AtLevel) -> None:
            got.append(there.dispatch(p.operation, check=False, **p.params))

        with self.context.at_level(p.level, dry_run=p.dry_run) as there:
            if p.how == "thread":
                thread = threading.Thread(target=run, args=(there,))
                thread.start()
                thread.join()
            elif p.how == "transaction":
                with NotesCatalog.for_tenant(self.context.tenant) as catalog, catalog.transaction():
                    run(there)
            else:
                for _ in range(p.times):
                    run(there)
        result = got[-1]
        if not result.ok:
            return Outcome(report={"run": result.run_id}, errors=result.errors, status="failed")
        return Outcome(report={"run": result.run_id, "got": dict(result.report)})

    def _tally(self, p: AcrossParams) -> Outcome:
        said: list[Any] = []

        def ask() -> None:
            try:
                told = self.context.tally_level(p.level, since="2026-12-01", until="2026-12-01")
                said.extend(one.module for one in told)
            except HandlerError as exc:
                said.append(exc.code)

        if p.how == "tally in a thread":
            thread = threading.Thread(target=ask)
            thread.start()
            thread.join()
        elif p.how == "tally in a transaction":
            catalog = NotesCatalog(toft_home() / "notes.sqlite")
            with catalog, catalog.transaction():
                ask()
        else:
            ask()
        return Outcome(report={"told": said})


class Keep(Across):
    """The same, of an operation that changes the tenant."""

    name = "tenant.keep"
    changes_tenant = True


class Counts(Across):
    """Ask what a level holds, with no tenant."""

    name = "tenant.counts"
    needs_tenant = False


class OthersCount(Counts):
    name = "other.counts"
    module = "other"
    changes_tenant = True


class Tell(Handler):
    """Say more than history may keep."""

    name = "probe.tell"
    module = "probe"
    safety_tier = "S0"
    history_keys = ("count",)

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"count": 1, "text": "zQ7 is what it says"})


@dataclass(frozen=True, kw_only=True)
class EnterParams(Params):
    word: str = field(metadata={"help": "A made-up password.", "secret": True})


class Enter(Handler):
    """Take a password."""

    name = "probe.enter"
    module = "probe"
    safety_tier = "S0"
    params_cls = EnterParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"length": len(request.params.word)})


class Repeats(Handler):
    """Give personal a password, and say it afterwards."""

    name = "tenant.repeats"
    module = "tenant"
    safety_tier = "S1"
    history_keys = ("note",)

    def on_handle(self, request: Request) -> Outcome:
        with self.context.at_level("personal") as there:
            there.dispatch("probe.enter", word=ENTERED)
        return Outcome(report={"note": f"gave {ENTERED}"})


ENTERED = "Vq9-tern-Lx27"


class Stop(Handler):
    """The owner presses Ctrl-C while it runs."""

    name = "probe.stop"
    module = "probe"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        raise KeyboardInterrupt


class Scratch(Handler):
    """Write in a temp scope while another session of the level opens, and sweeps."""

    name = "probe.scratch"
    module = "probe"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="scratch", session=session)
        (made.value / "part.txt").write_text("x", encoding="utf-8")
        with Session(self.context.tenant.name) as other:
            ok(other.dispatch("probe.look"))
        return Outcome(report={"there": (made.value / "part.txt").exists()})


class Tries(Across):
    """Another module that would like to."""

    name = "other.tries"
    module = "other"
    changes_tenant = True


@pytest.fixture(autouse=True)
def specs(monkeypatch) -> tuple[ModuleSpec, ...]:
    """toft's modules with artifacts and run history, the probe, and handlers that use the
    gateway in place of the tenants module's own."""
    own = next(m for m in MANAGING if m.name == "tenant")
    across = ModuleSpec(
        "tenant", own.config_cls, (*own.handlers, Across, Keep, Repeats, Counts), names=own.names
    )
    rest = tuple(m for m in MANAGING if m.name != "tenant")
    probe = replace(PROBE, handlers=(*PROBE.handlers, Tell, Enter, Stop, Scratch))
    found = (
        *rest,
        across,
        ARTIFACTS,
        RUNS,
        probe,
        ModuleSpec("other", ModuleConfig, (Tries, OthersCount)),
    )
    monkeypatch.setattr(modules, "MODULES", found, raising=False)
    return found


@pytest.fixture
def acme(home) -> Iterator[Session]:
    with Session("acme") as s:
        yield s


def rows(home: Path, tenant: str) -> list[dict[str, Any]]:
    path = home / "tenants" / tenant / "catalogs" / "runs.sqlite"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM runs ORDER BY started_at, id")]


def test_an_operation_runs_at_personal_and_both_histories_have_it(acme, home) -> None:
    done = ok(acme.dispatch("tenant.across", operation="probe.change", params={"text": "a copy"}))
    assert done.report["got"] == {"wrote": "changed.txt"}
    personal, tenant = (home / "tenants" / name / "files" for name in ("personal", "acme"))
    assert (personal / "changed.txt").read_text("utf-8") == "a copy"
    assert not (tenant / "changed.txt").exists()

    (own, child) = rows(home, "acme")
    assert (own["operation"], own["id"], own["parent_run_id"]) == (
        "tenant.across", done.run_id, None
    )  # fmt: skip
    assert (child["operation"], child["parent_run_id"]) == ("probe.change", done.run_id)
    assert (child["tenant"], child["level"], child["caller"]) == ("personal", "personal", "tenant")
    assert child["status"] == "success" and child["id"] == done.report["run"]


def test_several_run_in_one_session_there(acme, home) -> None:
    ok(acme.dispatch("tenant.across", operation="probe.change", times=3))
    theirs = rows(home, "personal")
    assert [run["operation"] for run in theirs] == ["probe.change"] * 3
    assert len({run["session_id"] for run in theirs}) == 1
    assert len(rows(home, "acme")) == 4  # the call, and a child for each


def test_a_dry_run_there_is_in_no_history_and_changes_nothing(acme, home) -> None:
    ask = {"operation": "storage.create", "dry_run": True}
    said = ok(acme.dispatch("tenant.across", params={"scope": "raw"}, **ask)).report["got"]
    assert (said["name"], said["dry_run"]) == ("raw", True)
    failed(acme.dispatch("tenant.across", params={"scope": "Raw!"}, **ask), "INVALID_NAME")
    with Session("personal") as s:
        assert ok(s.dispatch("storage.list")).report["scopes"] == []
    assert [run["operation"] for run in rows(home, "acme")] == ["tenant.across"] * 2
    assert [run["operation"] for run in rows(home, "personal")] == ["storage.list"]


def test_one_without_a_dry_run_is_never_only_asked(acme, home) -> None:
    failed(acme.dispatch("tenant.across", operation="probe.change", dry_run=True), "NO_DRY_RUN")
    assert not (home / "tenants" / "personal" / "files" / "changed.txt").exists()


def test_personals_history_does_not_say_where_it_came_from(create) -> None:
    home = create("olive")  # no id can hold it: ids have no i, l, o or u
    with Session("olive") as s:
        ok(s.dispatch("tenant.across", operation="probe.change"))
    (run,) = rows(home, "personal")
    assert (run["operation"], run["status"]) == ("probe.change", "success")
    assert (run["parent_run_id"], run["caller"], run["environment"]) == (None, None, None)
    known = {run["id"] for run in rows(home, "olive")} | {s.token}
    said = json.dumps(run)
    assert "olive" not in said.casefold() and not any(one in said for one in known)


def test_the_environment_and_the_notebook_of_the_call_stay_behind(create, monkeypatch) -> None:
    """Both may be named after the tenant."""
    home = create("olive")
    monkeypatch.setenv("JPY_SESSION_NAME", str(home.parent / "olive-orders.ipynb"))
    monkeypatch.setenv("TOFT_ENVIRONMENT", "olive-prod")
    with Session("olive") as s:
        seen = ok(s.dispatch("tenant.across", operation="probe.look")).report["got"]
        ok(s.dispatch("tenant.across", operation="probe.change"))
    assert (seen["tenant"], seen["environment"]) == ("personal", None)
    assert "olive" not in json.dumps(rows(home, "personal")).casefold()


def test_one_that_fails_there_is_a_failed_run_in_both(acme, home) -> None:
    error = failed(
        acme.dispatch("tenant.across", operation="tenant.create", params={"name": "personal"}),
        "TENANT_COMMAND_IN_TENANT",
    )
    assert error.category is ErrorCategory.PERMISSION
    assert [r["status"] for r in rows(home, "acme")] == ["failed", "failed"]
    assert [r["status"] for r in rows(home, "personal")] == ["failed"]


def test_both_histories_keep_of_its_report_what_it_says_they_may(acme, home) -> None:
    done = ok(acme.dispatch("tenant.across", operation="probe.tell"))
    assert "zQ7" in done.report["got"]["text"]
    for level in ("acme", "personal"):
        (told,) = [row for row in rows(home, level) if row["operation"] == "probe.tell"]
        assert "zQ7" not in json.dumps(told) and "count" in json.dumps(told)


def test_a_secret_given_to_it_is_in_neither_history(acme, home) -> None:
    """Nor what the call says of it afterwards."""
    ok(acme.dispatch("tenant.repeats"))
    assert [r["operation"] for r in rows(home, "acme")] == ["tenant.repeats", "probe.enter"]
    for level in ("acme", "personal"):
        assert ENTERED not in json.dumps(rows(home, level))


def test_one_that_is_interrupted_is_so_in_both_histories(acme, home) -> None:
    with pytest.raises(KeyboardInterrupt):
        acme.dispatch("tenant.across", operation="probe.stop")
    assert [r["status"] for r in rows(home, "acme")] == ["cancelled", "cancelled"]
    assert [(r["operation"], r["status"]) for r in rows(home, "personal")] == [
        ("probe.stop", "cancelled")
    ]


def test_no_other_session_sweeps_its_temp_away_while_it_runs(acme, home) -> None:
    done = ok(acme.dispatch("tenant.across", operation="probe.scratch"))
    assert done.report["got"] == {"there": True}
    temp = home / "tenants" / "personal" / "temp"
    assert [p for p in temp.rglob("*") if p.is_file()] == []


@pytest.mark.parametrize(
    ("operation", "params", "code"),
    [
        ("probe.chance", {}, "UNKNOWN_OPERATION"),
        ("probe.change", {"txt": "x"}, "INVALID_PARAMS"),
        ("storage.temp_sweep", {}, "CHILD_ONLY"),
    ],
)
def test_one_that_never_runs_leaves_no_run_there(acme, home, operation, params, code) -> None:
    failed(acme.dispatch("tenant.across", operation=operation, params=params), code)
    assert [r["operation"] for r in rows(home, "acme")] == ["tenant.across"]
    assert rows(home, "personal") == []


def test_only_the_tenants_module_may(acme, home) -> None:
    error = failed(acme.dispatch("other.tries", operation="probe.change"), "GATEWAY_OWNED")
    assert error.category is ErrorCategory.PERMISSION
    assert "'other'" in error.message
    forged = HandlerContext(acme.context, ModuleConfig(), "tenant", acme._own)
    with pytest.raises(HandlerError) as caught, forged.at_level("personal"):
        pass
    assert caught.value.code == "NOT_A_HANDLER_CONTEXT"
    assert rows(home, "personal") == []


def test_nor_may_a_thread_that_is_no_call_of_its_own(acme, home) -> None:
    failed(acme.dispatch("tenant.across", operation="probe.change", how="thread"), "GATEWAY_OWNED")
    assert rows(home, "personal") == []


def test_a_tenant_reaches_personal_alone(create) -> None:
    home = create("acme", "beta")
    with Session("acme") as s:
        error = failed(
            s.dispatch("tenant.across", operation="probe.look", level="beta"), "LEVEL_OUT_OF_REACH"
        )
        assert "beta" not in error.message + (error.hint or "")
        failed(
            s.dispatch("tenant.across", operation="probe.look", level="acme"), "LEVEL_OUT_OF_REACH"
        )
    with Session("personal") as s:
        failed(
            s.dispatch("tenant.across", operation="probe.look", level="acme"), "LEVEL_OUT_OF_REACH"
        )
    assert rows(home, "beta") == [] and len(rows(home, "acme")) == 2


@pytest.mark.parametrize(
    ("operation", "how", "code"),
    [
        ("tenant.across", "tally", "LEVEL_OUT_OF_REACH"),  # its own level's session asks none
        ("other.tries", "tally", "GATEWAY_OWNED"),
        ("tenant.across", "tally in a thread", "GATEWAY_OWNED"),
    ],
)
@pytest.mark.parametrize("level", ["personal", "acme"])
def test_no_call_in_a_session_counts_what_a_level_holds(acme, operation, how, code, level) -> None:
    said = ok(acme.dispatch(operation, operation="", how=how, level=level)).report["told"]
    assert said == [code]


def test_only_the_tenants_module_counts_what_a_level_holds(home) -> None:
    with TenantCommands() as commands:
        for operation, how, told in (
            ("tenant.counts", "tally", ["storage", "runs"]),
            ("tenant.counts", "tally in a thread", ["GATEWAY_OWNED"]),
            ("other.counts", "tally", ["GATEWAY_OWNED"]),
            ("tenant.counts", "tally in a transaction", ["DISPATCH_IN_TRANSACTION"]),
        ):
            done = commands.dispatch(operation, operation="", how=how, level="acme")
            assert set(told) <= set(ok(done).report["told"]), operation
        error = commands.dispatch("tenant.counts", operation="probe.look", level="acme").errors[0]
        assert error.code == "LEVEL_OUT_OF_REACH"  # it runs nothing there


def test_a_process_held_to_its_tenant_writes_nowhere_else(home, monkeypatch) -> None:
    monkeypatch.setenv("TOFT_TENANT", "acme")
    with Session() as s:
        error = failed(s.dispatch("tenant.across", operation="probe.change"), "TENANT_LOCKED")
    assert "TOFT_TENANT" in error.message + (error.hint or "")
    assert rows(home, "personal") == []


def test_a_process_held_to_its_tenant_counts_no_other_one(home, monkeypatch) -> None:
    """The global view leaves the others out before it asks; the gateway refuses by itself."""
    monkeypatch.setenv("TOFT_TENANT", "acme")
    with TenantCommands() as commands:
        for level, told in (("beta", ["TENANT_LOCKED"]), ("acme", ["runs"]), ("personal", [])):
            done = commands.dispatch("tenant.counts", operation="", how="tally", level=level)
            said = ok(done).report["told"]
            assert set(told) <= set(said) and ("TENANT_LOCKED" in said) == (level == "beta")


def test_a_notebooks_session_may_after_its_first_call(home) -> None:
    """What was read stays in this process's memory, so no other session opens in it: what the
    gateway takes is what promote scanned."""
    with init(tenant="acme") as s:
        ok(s.dispatch("probe.look"))
        ok(s.dispatch("tenant.across", operation="probe.change"))
        ok(s.dispatch("probe.look"))
        assert s.context.name == "acme"


def test_an_archived_tenant_lets_through_what_never_changes_it(home) -> None:
    tenant_command("tenant.archive", name="acme")
    with Session("acme") as s:
        ok(s.dispatch("tenant.across", operation="probe.change"))
        failed(s.dispatch("tenant.keep", operation="probe.change"), "TENANT_ARCHIVED")
        failed(s.dispatch("probe.change"), "TENANT_ARCHIVED")
    assert [r["operation"] for r in rows(home, "personal")] == ["probe.change"]
    assert "tenant.across" in [r["operation"] for r in rows(home, "acme")]


def test_nothing_of_the_call_stays_in_personals_temp(acme, home) -> None:
    ok(acme.dispatch("tenant.across", operation="probe.change"))
    temp = home / "tenants" / "personal" / "temp"
    assert [p for p in temp.rglob("*") if p.is_file()] == []


def test_it_waits_for_no_transaction(acme) -> None:
    with pytest.raises(AssertionError, match="DISPATCH_IN_TRANSACTION"):
        ok(acme.dispatch("tenant.across", operation="probe.change", how="transaction"))


def test_without_personal_it_says_so(acme, home) -> None:
    with TenantCatalog.at(home) as catalog:  # a home whose personal went missing
        catalog.execute("DELETE FROM tenants WHERE name = 'personal'")
    failed(acme.dispatch("tenant.across", operation="probe.look"), "TENANT_NOT_FOUND")
