"""The sessions module: what a session records of itself (`sessions.open`, `touch` and
`close`, run by the session only) and `sessions.list`. Driven through a Dispatcher, as the
session drives it: its bookkeeping by `session_call`."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ErrorCategory, ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.sessions import MODULE

TOKEN = "01JSESSI0N0000000000000000"
COLUMNS = {
    "token",
    "tenant",
    "environment",
    "notebook",
    "pid",
    "opened_at",
    "last_call_at",
    "expires_at",
    "status",
    "closed_at",
    "opened_by",
}


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult) -> Issue:
    assert result.status is Status.FAILED
    (error,) = result.errors
    assert error.hint  # every refusal says how to fix it
    return error


def at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def rows(home: Path, tenant: str) -> list[dict[str, Any]]:
    """The tenant's sessions catalog, read with sqlite3 itself."""
    path = home / "tenants" / tenant / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM sessions")]


def session(home: Path, tenant: str = "acme", token: str = TOKEN, **context) -> Dispatcher:
    d = Dispatcher(TenantContext.at(home, tenant, **context), {}, NullRunStore(), session_id=token)
    d.register(MODULE)
    return d


def test_open_records_the_session_with_its_tenant_environment_notebook_and_process(create):
    home = create("acme")
    d = session(home, environment="dev")
    report = ok(d.session_call("sessions.open", notebook="work/orders.ipynb"))
    assert report["token"] == TOKEN and report["tenant"] == "acme"
    assert (report["environment"], report["notebook"]) == ("dev", "work/orders.ipynb")
    assert report["pid"] == os.getpid() and report["status"] == "open"
    assert report["last_call_at"] is None  # no call yet
    opened = at(report["opened_at"])
    assert abs(datetime.now(opened.tzinfo) - opened) < timedelta(minutes=1)
    assert at(report["expires_at"]) - opened == timedelta(hours=12)
    (row,) = rows(home, "acme")
    assert set(row) == COLUMNS
    assert row == {**report, "closed_at": None}


@pytest.mark.parametrize("kind", ["notebook", "script", "console"])
def test_open_records_what_opened_the_session(create, kind):
    d = session(create("acme"))
    assert ok(d.session_call("sessions.open", opened_by=kind))["opened_by"] == kind
    (listed,) = ok(d.dispatch("sessions.list"))["sessions"]
    assert listed["opened_by"] == kind


def test_a_session_recorded_before_toft_kept_what_opened_it_still_lists(create):
    home = create("acme")
    ok(session(home).session_call("sessions.open", notebook="work/orders.ipynb"))
    path = home / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:  # as schema version 2 left it
        con.execute("ALTER TABLE sessions DROP COLUMN opened_by")
        con.execute("DROP INDEX jobs_untold")
        con.execute("ALTER TABLE jobs DROP COLUMN told")
        con.execute("ALTER TABLE jobs DROP COLUMN tries")
        con.execute("DROP TABLE job_effects")
        con.execute("PRAGMA user_version = 2")
        con.commit()
    (listed,) = ok(session(home).dispatch("sessions.list"))["sessions"]
    assert (listed["notebook"], listed["opened_by"]) == ("work/orders.ipynb", None)


def test_touch_records_the_last_call_and_moves_the_expiry(create):
    home = create("acme")
    d = session(home)
    ok(d.session_call("sessions.open"))
    report = ok(d.session_call("sessions.touch"))
    called = at(report["last_call_at"])
    assert at(report["expires_at"]) - called == timedelta(hours=12)
    assert rows(home, "acme")[0]["last_call_at"] == report["last_call_at"]


def test_open_again_brings_the_environment_up_to_date_and_keeps_when_it_opened(create):
    home = create("acme")
    first = ok(session(home).session_call("sessions.open", notebook="a.ipynb"))
    again = ok(session(home, environment="prod").session_call("sessions.open", notebook="a.ipynb"))
    assert again["environment"] == "prod" and again["opened_at"] == first["opened_at"]
    assert len(rows(home, "acme")) == 1


def test_close_marks_the_session_closed_and_list_leaves_it_out(create):
    home = create("acme")
    d = session(home)
    ok(d.session_call("sessions.open"))
    report = ok(d.session_call("sessions.close"))
    assert report["status"] == "closed" and report["closed_at"]
    assert ok(d.dispatch("sessions.list"))["sessions"] == []
    assert rows(home, "acme")[0]["status"] == "closed"
    assert ok(d.session_call("sessions.close"))["status"] == "closed"  # closing twice is fine
    e = err(d.session_call("sessions.touch"))  # a closed session is not touched
    assert (e.code, e.category) == ("SESSION_NOT_OPEN", ErrorCategory.CONFLICT)
    assert "toft.init()" in e.hint
    assert err(d.session_call("sessions.open")).code == "SESSION_NOT_OPEN"  # nor reopened


def test_list_shows_each_open_session_with_its_notebook_environment_and_expiry(create):
    home = create("acme")
    mine = session(home, environment="dev")
    ok(mine.session_call("sessions.open", notebook="a.ipynb"))
    other = session(home, token="01JSESSI0N0000000000000001")
    ok(other.session_call("sessions.open"))
    listed = ok(mine.dispatch("sessions.list"))["sessions"]
    assert [s["token"] for s in listed] == ["01JSESSI0N0000000000000001", TOKEN]  # newest first
    first = listed[1]
    assert (first["notebook"], first["tenant"], first["environment"]) == ("a.ipynb", "acme", "dev")
    assert first["expires_at"] and first["expired"] is False
    assert (first["current"], listed[0]["current"]) == (True, False)


def test_a_tenant_lists_only_its_own_sessions(create):
    home = create("acme", "beta")
    ok(session(home, "acme").session_call("sessions.open", notebook="acme-secret.ipynb"))
    beta = session(home, "beta", token="01JSESSI0N0000000000000002")
    assert ok(beta.dispatch("sessions.list"))["sessions"] == []
    # a read makes no catalog: beta holds no file acme's row could be in
    path = home / "tenants" / "beta" / "catalogs" / "sessions.sqlite"
    assert not path.exists()
    ok(beta.session_call("sessions.open"))
    listed = ok(beta.dispatch("sessions.list"))["sessions"]
    assert [s["token"] for s in listed] == ["01JSESSI0N0000000000000002"]
    assert b"acme-secret" not in path.read_bytes()


def test_the_bookkeeping_runs_in_an_archived_tenant(create):
    home = create("acme")
    d = session(home, archived=True)
    ok(d.session_call("sessions.open"))
    ok(d.session_call("sessions.touch"))
    ok(d.session_call("sessions.close"))


class Forger(Handler):
    """Tries to record a session as a child call of its own."""

    name = "forger.run"
    module = "forger"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        child = self.context.dispatch("sessions.close", check=False)
        if not child.errors:
            return Outcome(report={"code": "ran"})
        return Outcome(report={"code": child.errors[0].code, "hint": child.errors[0].hint})


@pytest.mark.parametrize(
    "operation", ["sessions.open", "sessions.touch", "sessions.close", "sessions.resume"]
)
def test_only_the_session_runs_its_bookkeeping(create, operation):
    home = create("acme")
    d = session(home)
    d.register(ModuleSpec("forger", ModuleConfig, (Forger,)))
    ok(d.session_call("sessions.open"))
    assert err(d.dispatch(operation)).code == "CHILD_ONLY"  # never from outside
    refused = ok(d.dispatch("forger.run"))  # nor by another module
    assert refused["code"] == "SESSION_ONLY"
    assert "toft.sessions.list()" in refused["hint"] and "toft sessions list" in refused["hint"]
    assert rows(home, "acme")[0]["status"] == "open"


def test_the_bookkeeping_never_writes_personal_read_from_a_tenant(create):
    home = create("acme")
    reader = session(home, "personal", read_only=True)
    e = err(reader.session_call("sessions.open"))
    assert e.code == "PERSONAL_READ_ONLY"
    assert not (home / "tenants" / "personal" / "catalogs" / "sessions.sqlite").exists()
    assert ok(reader.dispatch("sessions.list"))["sessions"] == []  # reading personal is fine


def test_the_session_s_own_operations_are_hidden(create):
    hidden = {h.name: h.hidden for h in MODULE.handlers}
    assert hidden == {
        "sessions.open": True,
        "sessions.touch": True,
        "sessions.close": True,
        "sessions.resume": True,
        "sessions.list": False,
        "sessions.jobs": True,  # what the console lists beside a notebook
        "sessions.waiting_jobs": True,  # what archiving a tenant counts
        "sessions.finish": False,
        "sessions.doctor": False,
        # the jobs' grant records: steps of the runtimes, storage and runs modules' work
        "sessions.job_started": True,
        "sessions.job_finishing": True,
        "sessions.job_effects_applied": True,
        "sessions.job_ended": True,
        "sessions.job_told": True,
        "sessions.jobs_to_collect": True,
        "sessions.job_temps": True,
        "sessions.jobs_left": True,
        "sessions.running_job": True,
        "sessions.cancel_job": True,
        "sessions.held_jobs": True,  # what `toft.current()` reads, recording no run
        "sessions.notebooks": True,  # where the notebook is that run history has by its name alone
    }
    assert {h.name: h.safety_tier for h in MODULE.handlers} == dict.fromkeys(hidden, "S0")
