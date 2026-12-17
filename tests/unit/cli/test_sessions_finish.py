"""`toft sessions finish TOKEN` and the sessions doctor in `toft doctor`: a session whose
process is gone is finished from a terminal. The sessions catalog's clock (`catalog.now`) is
set by the tests: 12 hours pass without anyone waiting."""

from __future__ import annotations

import importlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.sessions import MODULE as SESSIONS
from toft.sessions import catalog
from toft.storage import MODULE as STORAGE

T0 = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)


@dataclass
class Clock:
    at: datetime = T0

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def clock(monkeypatch) -> Clock:
    found = Clock()
    monkeypatch.setattr(catalog, "now", found)
    return found


@pytest.fixture
def no_opening_sweep(monkeypatch) -> None:
    """The command's own session sweeps no temp scopes as it opens, so what a finish
    discards is the finish's own work."""
    monkeypatch.setattr(importlib.import_module("toft.session"), "SWEEP", "storage.no_sweep")


class Scratch(Handler):
    """Makes a temp scope for its session, as a call that needs one does."""

    name = "scratch.make"
    module = "scratch"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="p", session=session)
        return Outcome(report=made.report)


@dataclass(frozen=True)
class Dead:
    token: str
    scope: str
    temp: Path


def dead_kernel(notebook: str | None = None) -> Dead:
    """A session of acme that opened, made a temp scope and whose process went without
    closing it: its record stays open, its temp scope stays, its lock is free."""
    d = Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore(), session_id=new_id())
    for spec in (SESSIONS, STORAGE, ModuleSpec("scratch", ModuleConfig, (Scratch,))):
        d.register(spec)
    d.session_call("sessions.open", notebook=notebook).raise_for_error()
    made = d.dispatch("scratch.make").raise_for_error().report
    d.close()
    return Dead(str(d.session_id), str(made["scope"]), Path(made["path"]))


def listed(run) -> list[str]:
    code, out, _ = run("sessions", "list", "--json")
    assert code == 0
    return [s["token"] for s in json.loads(out)["report"]["sessions"]]


def test_finish_ends_an_open_session_now_and_list_no_longer_shows_it(
    run, acme, clock, no_opening_sweep
):
    dead = dead_kernel(notebook="work/orders.ipynb")
    assert listed(run) == [dead.token] and dead.temp.exists()
    code, out, err = run("sessions", "finish", dead.token, "--json")
    assert code == 0, err
    report = json.loads(out)["report"]
    assert (report["token"], report["status"]) == (dead.token, "finished")
    assert report["temp_discarded"] == [dead.scope] and not dead.temp.exists()
    assert listed(run) == []


def test_finish_prints_what_it_finished(run, acme, clock):
    dead = dead_kernel()
    code, out, _ = run("sessions", "finish", dead.token)
    assert code == 0 and f"token: {dead.token}" in out and "status: finished" in out


def test_an_unknown_or_finished_token_is_refused_naming_sessions_list(run, acme, clock):
    code, _, err = run("sessions", "finish", new_id())
    assert code == 3 and "SESSION_NOT_FOUND" in err and "toft sessions list" in err
    dead = dead_kernel()
    assert run("sessions", "finish", dead.token)[0] == 0
    code, out, _ = run("sessions", "finish", dead.token, "--json")
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "SESSION_NOT_OPEN" and "toft sessions list" in error["hint"]


def test_last_names_no_session_here(run, acme, clock):
    """@last is the artifacts module's word for artifacts, scopes and projects; the tenant's
    most recent session is `toft.init("@last")`'s own, never a field's shortcut."""
    dead = dead_kernel()
    code, _, err = run("sessions", "finish", "@last")
    assert code == 3 and "NOT_AVAILABLE" in err
    assert listed(run) == [dead.token]


def test_toft_doctor_finishes_every_expired_session_and_lists_each(
    run, acme, clock, no_opening_sweep
):
    dead = dead_kernel(notebook="work/orders.ipynb")
    clock.at += timedelta(hours=12)
    code, out, err = run("doctor")
    assert code == 0, out + err  # what it fixed is no finding
    lines = out.splitlines()
    assert "sessions.doctor: ok" in lines
    (note,) = [x for x in lines if x.startswith("  note SESSION_FINISHED")]
    assert dead.token in note and "work/orders.ipynb" in note
    assert listed(run) == [] and not dead.temp.exists()


def test_sessions_doctor_dry_run_lists_and_finishes_nothing(run, acme, clock):
    dead = dead_kernel()
    clock.at += timedelta(hours=13)
    code, out, _ = run("sessions", "doctor", "--dry-run", "--json")
    report = json.loads(out)["report"]
    assert code == 0 and [r["token"] for r in report["expired"]] == [dead.token]
    assert listed(run) == [dead.token]
