"""The way from a call in a tenant's session into personal (`TenantGateway`): one operation, run
in a session of personal's own and recorded in both, for the tenants module alone."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ErrorCategory, ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantCatalog
from toft.dispatch import Handler, HandlerContext, ModuleSpec, Outcome, Request
from toft.runs import MODULE as RUNS
from toft.session import Session, init
from toft.testing import failed, ok, tenant_command

from .conftest import MANAGING, PROBE, NotesCatalog


@dataclass(frozen=True, kw_only=True)
class AcrossParams(Params):
    operation: str = field(metadata={"help": "What to run there."})
    params: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})
    level: str = field(default="personal", metadata={"help": "Where."})
    how: str = field(default="", metadata={"help": "`thread` or `transaction`."})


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

        def run() -> None:
            got.append(self.context.dispatch_in(p.level, p.operation, check=False, **p.params))

        if p.how == "thread":
            thread = threading.Thread(target=run)
            thread.start()
            thread.join()
        elif p.how == "transaction":
            with NotesCatalog.for_tenant(self.context.tenant) as catalog, catalog.transaction():
                run()
        else:
            run()
        (result,) = got
        if not result.ok:
            return Outcome(report={"run": result.run_id}, errors=result.errors, status="failed")
        return Outcome(report={"run": result.run_id, "got": dict(result.report)})


class Keep(Across):
    """The same, of an operation that changes the tenant."""

    name = "tenant.keep"
    changes_tenant = True


class Tries(Across):
    """Another module that would like to."""

    name = "other.tries"
    module = "other"
    changes_tenant = True


@pytest.fixture(autouse=True)
def specs(monkeypatch) -> tuple[ModuleSpec, ...]:
    """toft's modules with run history, the probe, and handlers that use the gateway in place of
    the tenants module's own."""
    own = next(m for m in MANAGING if m.name == "tenant")
    across = ModuleSpec("tenant", own.config_cls, (*own.handlers, Across, Keep), names=own.names)
    rest = tuple(m for m in MANAGING if m.name != "tenant")
    found = (*rest, across, RUNS, PROBE, ModuleSpec("other", ModuleConfig, (Tries,)))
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


def test_personals_history_does_not_say_where_it_came_from(acme, home) -> None:
    ok(acme.dispatch("tenant.across", operation="probe.change"))
    (run,) = rows(home, "personal")
    assert (run["operation"], run["status"]) == ("probe.change", "success")
    assert (run["parent_run_id"], run["caller"], run["environment"]) == (None, None, None)
    known = {run["id"] for run in rows(home, "acme")} | {acme.token}
    said = json.dumps(run)
    assert "acme" not in said.casefold() and not any(one in said for one in known)


def test_the_environment_and_the_notebook_of_the_call_stay_behind(home, monkeypatch) -> None:
    """Both may be named after the tenant."""
    monkeypatch.setenv("JPY_SESSION_NAME", str(home.parent / "acme-orders.ipynb"))
    monkeypatch.setenv("TOFT_ENVIRONMENT", "acme-prod")
    with Session("acme") as s:
        seen = ok(s.dispatch("tenant.across", operation="probe.look")).report["got"]
        ok(s.dispatch("tenant.across", operation="probe.change"))
    assert (seen["tenant"], seen["environment"]) == ("personal", None)
    assert "acme" not in json.dumps(rows(home, "personal")).casefold()


def test_one_that_fails_there_is_a_failed_run_in_both(acme, home) -> None:
    error = failed(
        acme.dispatch("tenant.across", operation="tenant.create", params={"name": "personal"}),
        "TENANT_COMMAND_IN_TENANT",
    )
    assert error.category is ErrorCategory.PERMISSION
    assert [r["status"] for r in rows(home, "acme")] == ["failed", "failed"]
    assert [r["status"] for r in rows(home, "personal")] == ["failed"]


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
    result = forged.dispatch_in("personal", "probe.change", check=False)
    assert result.errors[0].code == "NOT_A_HANDLER_CONTEXT"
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


def test_a_process_held_to_its_tenant_writes_nowhere_else(home, monkeypatch) -> None:
    monkeypatch.setenv("TOFT_TENANT", "acme")
    with Session() as s:
        error = failed(s.dispatch("tenant.across", operation="probe.change"), "TENANT_LOCKED")
    assert "TOFT_TENANT" in error.message + (error.hint or "")
    assert rows(home, "personal") == []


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
