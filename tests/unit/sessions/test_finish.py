"""Finishing a session whose process is gone: `sessions.finish TOKEN`, `sessions.resume` (what
`toft.init()` runs for itself) and `sessions.doctor`. Driven through a Dispatcher, as the
session drives it: its bookkeeping by `session_call`. Time is the sessions catalog's clock
(`catalog.now`), set by each test: 12 hours pass without anyone waiting."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.core import processes
from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request, RunStart
from toft.runs import MODULE as RUNS
from toft.runs.catalog import RunHistory, RunsConfig
from toft.sessions import MODULE as SESSIONS
from toft.sessions import catalog
from toft.sessions import finish as finishing
from toft.storage import MODULE as STORAGE

from ..conftest import job_record

T0 = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)


class Scratch(Handler):
    """Makes a temp scope for its session and writes in it, as a call that needs one does."""

    name = "scratch.make"
    module = "scratch"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        made = self.context.dispatch(
            "storage.temp_create", purpose="scratch", session=self.context.dispatcher.session_id
        )
        (made.value / "part.arrow").write_bytes(b"ARROW1")
        return Outcome(report=made.report)


@dataclass(frozen=True, kw_only=True)
class ForgottenParams(Params):
    run: str = field(metadata={"help": "The run."})
    status: str = field(metadata={"help": "How it stands."})


class Forgotten(Handler):
    """What a `scratch.make` ends with: it knows nothing of the run, and warns of it."""

    name = "scratch.forgotten"
    module = "scratch"
    safety_tier = "S0"
    params_cls = ForgottenParams
    hidden = child_only = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(warnings=(Issue("NOTHING_KNOWN", request.params.run),))


SCRATCH = ModuleSpec("scratch", ModuleConfig, (Scratch, Forgotten))


@dataclass
class Clock:
    """The sessions catalog's time: `at` until a test moves it."""

    at: datetime = T0

    def __call__(self) -> datetime:
        return self.at

    def passes(self, **delta: float) -> None:
        self.at += timedelta(**delta)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    found = Clock()
    monkeypatch.setattr(catalog, "now", found)
    return found


@pytest.fixture
def home(create, clock) -> Path:
    return create("acme")


def session(
    home: Path, token: str | None = None, *, history: bool = True, **context: Any
) -> Dispatcher:
    """A session's Dispatcher on acme (or `tenant=`), with sessions, storage, runs and a
    module that makes temp scopes, keeping run history when `history`."""
    tenant = TenantContext.at(home, context.pop("tenant", "acme"), **context)
    store = RunHistory(tenant, RunsConfig()) if history else NullRunStore()
    d = Dispatcher(tenant, {}, store, session_id=token or new_id())
    for spec in (SESSIONS, STORAGE, RUNS, SCRATCH):
        d.register(spec)
    return d


@dataclass(frozen=True)
class Dead:
    """What a dead kernel left: its open session's token, a temp scope and a run in flight."""

    token: str
    temp: Path
    run_id: str


def dead_kernel(home: Path, notebook: str | None = None, environment: str | None = None) -> Dead:
    """A session that opened, made a temp scope, was in the middle of a call, and whose
    process died: its record stays open, its temp scope stays, its run stays `running` (in
    this process, so only finishing it shows it as interrupted) and the OS dropped its lock
    (storage's handlers let it go as the Dispatcher closes, never recording a close)."""
    d = session(home, environment=environment)
    d.session_call("sessions.open", notebook=notebook).raise_for_error()
    d.session_call("storage.temp_sweep", session=d.session_id).raise_for_error()
    temp = Path(d.dispatch("scratch.make").raise_for_error().report["path"])
    run_id = new_id()
    RunHistory(d.tenant, RunsConfig()).started(
        RunStart(
            run_id=run_id,
            operation="scratch.make",
            module="scratch",
            safety_tier="S0",
            caller=None,
            parent_run_id=None,
            tenant="acme",
            level="tenant",
            environment=environment,
            session_id=str(d.session_id),
            params={},
        )
    )
    d.close()
    return Dead(str(d.session_id), temp, run_id)


@pytest.fixture
def me(home) -> Iterator[Dispatcher]:
    """The session that finishes the others, holding its own lock as an open session does."""
    with session(home) as d:
        d.session_call("sessions.open").raise_for_error()
        d.session_call("storage.temp_sweep", session=d.session_id).raise_for_error()
        yield d


def rows(home: Path, tenant: str = "acme") -> dict[str, dict[str, Any]]:
    """The tenant's sessions catalog by token, read with sqlite3 itself."""
    path = home / "tenants" / tenant / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return {r["token"]: dict(r) for r in con.execute("SELECT * FROM sessions")}


def run_status(d: Dispatcher, run_id: str) -> str:
    return d.dispatch("runs.show", run_id=run_id).raise_for_error().report["status"]


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult, code: str) -> Issue:
    assert result.status is Status.FAILED, result.report
    (error,) = result.errors
    assert error.code == code, error
    assert error.hint  # every refusal says how to fix it
    return error


def resume(d: Dispatcher, token: str | None = None, notebook: str | None = None):
    return d.session_call("sessions.resume", token=token, notebook=notebook)


# -- sessions.finish ---------------------------------------------------------------------------


def test_finish_ends_a_gone_session_its_temp_scopes_and_runs(home, me, clock):
    dead = dead_kernel(home, notebook="orders.ipynb", environment="dev")
    assert run_status(me, dead.run_id) == "running"  # its pid is this live process
    clock.passes(minutes=5)
    report = ok(me.dispatch("sessions.finish", token=dead.token))
    assert report["token"] == dead.token and report["status"] == "finished"
    assert report["temp_discarded"] == [dead.temp.name] and report["runs_interrupted"] == 1
    assert (report["notebook"], report["environment"]) == ("orders.ipynb", "dev")
    row = rows(home)[dead.token]
    assert row["status"] == "finished" and row["closed_at"] == "2026-12-17T09:05:00+00:00"
    assert not dead.temp.exists()
    assert run_status(me, dead.run_id) == "interrupted"
    listed = ok(me.dispatch("sessions.list"))["sessions"]
    assert [s["token"] for s in listed] == [me.session_id]  # it is listed no more
    assert rows(home)[me.session_id]["status"] == "open"  # the new one works on


def test_what_its_runs_ends_warn_of_is_passed_on(home, me, monkeypatch):
    dead = dead_kernel(home)
    monkeypatch.setattr(Scratch, "ends_with", "scratch.forgotten")
    done = me.dispatch("sessions.finish", token=dead.token)
    assert done.status is Status.SUCCESS and done.report["runs_interrupted"] == 1
    assert [(w.code, w.message) for w in done.warnings] == [("NOTHING_KNOWN", dead.run_id)]


def test_finish_works_at_once_on_an_expired_session(home, me, clock):
    dead = dead_kernel(home)
    clock.passes(hours=13)
    assert ok(me.dispatch("sessions.finish", token=dead.token))["status"] == "finished"


def test_finish_refuses_an_unknown_or_ended_token_naming_sessions_list(home, me):
    e = err(me.dispatch("sessions.finish", token=new_id()), "SESSION_NOT_FOUND")
    assert "toft sessions list" in e.hint
    dead = dead_kernel(home)
    ok(me.dispatch("sessions.finish", token=dead.token))
    e = err(me.dispatch("sessions.finish", token=dead.token), "SESSION_NOT_OPEN")
    assert "finished" in e.message and "toft sessions list" in e.hint
    with session(home) as closed:
        closed.session_call("sessions.open").raise_for_error()
        closed.session_call("sessions.close").raise_for_error()
    e = err(me.dispatch("sessions.finish", token=closed.session_id), "SESSION_NOT_OPEN")
    assert "closed" in e.message


@pytest.mark.parametrize("token", ["../../x", "a" * 27, "sk-live-123", "x y"])
def test_a_token_that_is_no_token_is_never_repeated(home, me, token):
    e = err(me.dispatch("sessions.finish", token=token), "SESSION_NOT_FOUND")
    assert token not in e.message + (e.hint or "")


def test_finish_never_ends_a_live_session(home, me):
    with session(home) as live:  # open in this process: it holds its lock
        live.session_call("sessions.open").raise_for_error()
        made = Path(live.dispatch("scratch.make").raise_for_error().report["path"])
        e = err(me.dispatch("sessions.finish", token=live.session_id), "SESSION_LIVE")
        assert "this process" in e.message and "toft sessions list" in e.hint
        assert rows(home)[live.session_id]["status"] == "open" and made.is_dir()
        assert ok(live.dispatch("scratch.make"))  # it works on


def test_a_session_takes_over_the_jobs_of_the_one_it_resumed_only(home, me, tmp_path):
    """As it records itself: the running jobs of the session it finished become its own. Those
    of a session that is open, whatever names it, stay where they are."""
    worker = processes.ProcessIdentity(os.getpid(), processes.start_or_empty(os.getpid()))
    dead = dead_kernel(home)
    with catalog.SessionsCatalog.for_tenant(me.tenant) as sessions:
        jobs = {}
        for token in (dead.token, str(me.session_id)):
            jobs[token] = job_record(temp=tmp_path / token, worker=worker, session=token)
            sessions.job_started(jobs[token])
    with session(home) as new:
        assert ok(new.session_call("sessions.resume", token=dead.token))["resumed"]
        for resumed in (dead.token, me.session_id, new_id()):  # its own, an open one, nobody's
            new.session_call("sessions.open", resumed=resumed).raise_for_error()
        held = ok(new.session_call("sessions.held_jobs"))["jobs"]
        assert held == [jobs[dead.token].run_id]
        assert ok(me.session_call("sessions.held_jobs"))["jobs"] == [jobs[me.session_id].run_id]


# -- two at once ------------------------------------------------------------------------------


@pytest.fixture
def meanwhile(monkeypatch) -> Callable[[Callable[[str], None]], None]:
    """`meanwhile(act)`: `act(token)` runs while a finish holds the session's lock, right
    before it marks the record finished (`finish.pause`), once; no timing involved."""

    def set_act(act: Callable[[str], None]) -> None:
        done: list[str] = []

        def pause(token: str) -> None:
            if not done:
                done.append(token)
                act(token)

        monkeypatch.setattr(finishing, "pause", pause)

    return set_act


def finish_elsewhere(home: Path, token: str) -> dict[str, Any]:
    """`toft sessions finish TOKEN --json` in a process of its own: the result contract."""
    code = (
        "import sys\nfrom toft.cli import main\n"
        "raise SystemExit(main(['--json', '--tenant', 'acme', 'sessions', 'finish', sys.argv[1]]))"
    )
    env = {**os.environ, "TOFT_HOME": str(home)}
    done = subprocess.run(
        [sys.executable, "-c", code, token], env=env, capture_output=True, text=True, timeout=120
    )
    return json.loads(done.stdout)


def mark_finished(home: Path, token: str) -> None:
    """What a finisher that ignored the lock would leave: the record marked finished."""
    path = home / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.execute("UPDATE sessions SET status = 'finished' WHERE token = ?", (token,))
        con.commit()


def test_while_one_finishes_a_session_nobody_else_can_then_it_is_ended(home, me, meanwhile):
    dead = dead_kernel(home, notebook="orders.ipynb")
    seen: list[str] = []

    def others_try(token: str) -> None:
        with session(home) as other:  # another session of this process
            other.session_call("sessions.open", notebook="orders.ipynb").raise_for_error()
            seen.append(err(other.dispatch("sessions.finish", token=token), "SESSION_LIVE").code)
            seen.append(err(resume(other, token=token), "SESSION_LIVE").code)
            assert ok(resume(other, notebook="orders.ipynb"))["resumed"] is None  # passed over
            err(resume(other, token="@last"), "SESSION_NOT_FOUND")  # none of them is gone
        (error,) = finish_elsewhere(home, token)["errors"]  # and another process
        seen.append(error["code"])

    meanwhile(others_try)
    assert ok(me.dispatch("sessions.finish", token=dead.token))["status"] == "finished"
    assert seen == ["SESSION_LIVE", "SESSION_LIVE", "SESSION_LIVE"]
    with session(home) as late:  # once it is done: the clear answer
        e = err(late.dispatch("sessions.finish", token=dead.token), "SESSION_NOT_OPEN")
        assert "finished" in e.message
        err(resume(late, token=dead.token), "SESSION_NOT_OPEN")


def test_a_finish_whose_record_ended_meanwhile_is_session_not_open(home, me, meanwhile):
    dead = dead_kernel(home)
    meanwhile(lambda token: mark_finished(home, token))
    e = err(me.dispatch("sessions.finish", token=dead.token), "SESSION_NOT_OPEN")
    assert dead.token in e.message
    with session(home) as late:  # it let the lock go: the answer is the record's, not LIVE
        err(late.dispatch("sessions.finish", token=dead.token), "SESSION_NOT_OPEN")


def test_a_resume_that_loses_the_race_opens_fresh_or_says_so(home, me, meanwhile):
    dead = dead_kernel(home, notebook="orders.ipynb")
    meanwhile(lambda token: mark_finished(home, token))
    assert ok(resume(me, notebook="orders.ipynb"))["resumed"] is None  # the notebook's own
    other = dead_kernel(home)
    meanwhile(lambda token: mark_finished(home, token))
    err(resume(me, token=other.token), "SESSION_NOT_OPEN")  # one named: the clear answer
    assert rows(home)[dead.token]["status"] == "finished"


def test_a_session_never_finishes_itself(home, me):
    e = err(me.dispatch("sessions.finish", token=me.session_id), "SESSION_CURRENT")
    assert "s.close()" in e.hint
    assert rows(home)[me.session_id]["status"] == "open"


def test_finish_reaches_only_its_own_tenant(create, clock):
    home = create("acme", "beta")
    dead = dead_kernel(home)
    with session(home, tenant="beta") as beta:
        err(beta.dispatch("sessions.finish", token=dead.token), "SESSION_NOT_FOUND")
    assert rows(home)[dead.token]["status"] == "open" and dead.temp.is_dir()


def test_finish_runs_in_an_archived_tenant_and_never_writes_personal_read_from_one(home):
    dead = dead_kernel(home)
    with session(home, archived=True) as archived:
        ok(archived.dispatch("sessions.finish", token=dead.token))
    with session(home, tenant="personal", read_only=True, history=False) as reader:
        err(reader.dispatch("sessions.finish", token=dead.token), "PERSONAL_READ_ONLY")


def test_finish_without_run_history_ends_the_rest(home):
    dead = dead_kernel(home)
    d = Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore())
    for spec in (SESSIONS, STORAGE):  # no runs module: no runs to end
        d.register(spec)
    with d:
        report = ok(d.dispatch("sessions.finish", token=dead.token))
    assert report["runs_interrupted"] == 0 and not dead.temp.exists()


def test_finish_is_shown_and_s0_and_a_token_completes_from_the_open_sessions(home):
    infos = {o.name: o for o in session(home).operations()}
    finish = infos["sessions.finish"]
    assert (finish.hidden, finish.child_only, finish.safety_tier) == (False, False, "S0")
    source = SESSIONS.names["session"]
    assert (source.operation, source.key, source.field) == ("sessions.list", "sessions", "token")


# -- sessions.resume ---------------------------------------------------------------------------


def test_resume_finishes_the_notebooks_own_session(home, me):
    dead = dead_kernel(home, notebook="orders.ipynb", environment="dev")
    other = dead_kernel(home, notebook="other.ipynb")
    report = ok(resume(me, notebook="orders.ipynb"))
    assert report["resumed"]["token"] == dead.token
    assert report["resumed"]["environment"] == "dev"
    assert rows(home)[dead.token]["status"] == "finished" and not dead.temp.exists()
    assert rows(home)[other.token]["status"] == "open" and other.temp.is_dir()


def test_resume_takes_the_notebooks_most_recent_session(home, me, clock):
    older = dead_kernel(home, notebook="orders.ipynb")
    clock.passes(minutes=1)
    newer = dead_kernel(home, notebook="orders.ipynb", environment="prod")
    assert ok(resume(me, notebook="orders.ipynb"))["resumed"]["token"] == newer.token
    assert rows(home)[older.token]["status"] == "open"  # it expires in its own time


def test_resume_with_nothing_to_resume_resumes_nothing(home, me):
    dead = dead_kernel(home)  # a script's: no notebook
    assert ok(resume(me))["resumed"] is None  # a script resumes nothing by itself
    assert ok(resume(me, notebook="new.ipynb"))["resumed"] is None
    assert rows(home)[dead.token]["status"] == "open"


def test_resume_passes_over_the_notebooks_live_session(home, me):
    with session(home) as live:
        live.session_call("sessions.open", notebook="orders.ipynb").raise_for_error()
        live.session_call("storage.temp_sweep", session=live.session_id).raise_for_error()
        assert ok(resume(me, notebook="orders.ipynb"))["resumed"] is None
        assert rows(home)[live.session_id]["status"] == "open"


def test_resume_takes_any_open_session_by_its_token(home, me):
    dead = dead_kernel(home, notebook="elsewhere.ipynb", environment="dev")
    report = ok(resume(me, token=dead.token, notebook="mine.ipynb"))
    assert report["resumed"]["token"] == dead.token and report["resumed"]["environment"] == "dev"
    assert rows(home)[dead.token]["status"] == "finished"


def test_resume_by_token_refuses_unknown_ended_and_live_sessions(home, me):
    err(resume(me, token=new_id()), "SESSION_NOT_FOUND")
    with session(home) as live:
        live.session_call("sessions.open").raise_for_error()
        live.session_call("storage.temp_sweep", session=live.session_id).raise_for_error()
        err(resume(me, token=live.session_id), "SESSION_LIVE")
    dead = dead_kernel(home)
    ok(resume(me, token=dead.token))
    err(resume(me, token=dead.token), "SESSION_NOT_OPEN")


def test_last_takes_the_most_recently_active_session_whose_process_is_gone(home, me, clock):
    first = dead_kernel(home, environment="dev")
    clock.passes(minutes=1)
    second = dead_kernel(home)
    clock.passes(minutes=1)
    with session(home, first.token) as back:  # the first had a call after the second opened
        back.session_call("sessions.touch").raise_for_error()
    clock.passes(minutes=1)
    with session(home) as live:  # the newest, but open in this process: passed over
        live.session_call("sessions.open").raise_for_error()
        live.session_call("storage.temp_sweep", session=live.session_id).raise_for_error()
        report = ok(resume(me, token="@last"))
    assert report["resumed"]["token"] == first.token
    assert rows(home)[second.token]["status"] == "open"


def test_last_with_no_session_to_resume_is_session_not_found(home, me):
    e = err(resume(me, token="@last"), "SESSION_NOT_FOUND")
    assert "toft.init()" in e.hint


def test_an_expired_session_is_never_resumed(home, me, clock):
    dead = dead_kernel(home, notebook="orders.ipynb")
    clock.passes(hours=12)  # exactly 12 hours without a call
    for token in (dead.token, "@last"):
        e = err(resume(me, token=token), "SESSION_EXPIRED")
        assert "toft.init()" in e.hint and dead.token in e.message
        assert "12 hours without a call" in e.message
    assert rows(home)[dead.token]["status"] == "open"  # refused: nothing changed
    report = ok(resume(me, notebook="orders.ipynb"))  # the next plain toft.init()
    assert report["resumed"] is None
    assert [f["token"] for f in report["finished"]] == [dead.token]  # finished, not resumed
    assert rows(home)[dead.token]["status"] == "finished" and not dead.temp.exists()


def test_one_second_short_of_12_hours_is_not_expired(home, me, clock):
    dead = dead_kernel(home)
    clock.passes(hours=12, seconds=-1)
    assert ok(resume(me, token=dead.token))["resumed"]["token"] == dead.token


def test_every_resume_finishes_each_expired_gone_session_and_leaves_a_live_one(home, me, clock):
    gone = [dead_kernel(home, notebook=f"{n}.ipynb") for n in "abc"]
    with session(home) as idle:  # opened at the same time, alive all along
        idle.session_call("sessions.open").raise_for_error()
        idle.session_call("storage.temp_sweep", session=idle.session_id).raise_for_error()
        clock.passes(hours=13)
        fresh = dead_kernel(home)  # gone, but not expired
        report = ok(resume(me))
        assert sorted(f["token"] for f in report["finished"]) == sorted(g.token for g in gone)
        found = rows(home)
        assert {found[g.token]["status"] for g in gone} == {"finished"}
        assert found[idle.session_id]["status"] == "open"  # its process holds it
        assert found[fresh.token]["status"] == "open"


@pytest.mark.parametrize(
    "expires",
    ["2026-12-18T09:00:01+00:00", "not a time", "2026-12-17T20:00:00"],  # ahead, junk, no zone
)
def test_an_expiry_no_call_could_have_set_counts_as_expired(home, me, expires):
    """A clock that was ahead, or a row changed by hand: no route resumes it, and it is not
    told as 12 hours without a call."""
    dead = dead_kernel(home)
    path = home / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.execute("UPDATE sessions SET expires_at = ? WHERE token = ?", (expires, dead.token))
        con.commit()
    e = err(resume(me, token=dead.token), "SESSION_EXPIRED")
    assert "can't be trusted" in e.message and "12 hours" not in e.message
    assert "toft.init()" in (e.hint or "")


def test_resume_is_the_sessions_own_and_never_writes_personal(home, me):
    err(me.dispatch("sessions.resume"), "CHILD_ONLY")
    with session(home, tenant="personal", read_only=True, history=False) as reader:
        err(resume(reader), "PERSONAL_READ_ONLY")


# -- sessions.doctor ---------------------------------------------------------------------------


def test_doctor_finishes_every_expired_session_and_lists_each(home, me, clock):
    gone = dead_kernel(home, notebook="orders.ipynb")
    fresh = dead_kernel(home)
    clock.passes(hours=6)
    later = dead_kernel(home)
    clock.passes(hours=7)  # the first two expired, the last did not
    result = me.dispatch("sessions.doctor")
    report = ok(result)
    assert sorted(f["token"] for f in report["finished"]) == sorted([gone.token, fresh.token])
    notes = {n["message"].split()[1]: n for n in report["notes"]}
    assert set(notes) == {gone.token, fresh.token}
    assert notes[gone.token]["code"] == "SESSION_FINISHED"
    assert "orders.ipynb" in notes[gone.token]["message"]
    assert result.warnings == ()  # what it fixed is no finding
    assert rows(home)[later.token]["status"] == "open"
    assert ok(me.dispatch("sessions.doctor"))["finished"] == []  # nothing left


def test_doctor_dry_run_finishes_nothing(home, me, clock):
    dead = dead_kernel(home)
    clock.passes(hours=13)
    report = ok(me.dispatch("sessions.doctor", dry_run=True))
    assert [r["token"] for r in report["expired"]] == [dead.token] and report["finished"] == []
    assert report["notes"][0]["code"] == "SESSION_WOULD_FINISH"
    assert rows(home)[dead.token]["status"] == "open" and dead.temp.is_dir()


def test_doctor_leaves_an_expired_session_its_process_holds(home, me, clock):
    with session(home) as idle:
        idle.session_call("sessions.open").raise_for_error()
        idle.session_call("storage.temp_sweep", session=idle.session_id).raise_for_error()
        clock.passes(hours=13)
        report = ok(me.dispatch("sessions.doctor"))
        assert [r["token"] for r in report["live"]] == [idle.session_id]
        assert report["notes"][0]["code"] == "SESSION_IDLE"
        assert rows(home)[idle.session_id]["status"] == "open"


def test_a_session_doctor_cannot_finish_is_a_finding_with_the_command(home, me, clock, monkeypatch):
    from toft.storage import temp_sweep

    dead = dead_kernel(home)
    clock.passes(hours=13)

    def broken(tenant, owner, *kept):
        raise OSError("the disk")

    monkeypatch.setattr(temp_sweep, "finish", broken)
    result = me.dispatch("sessions.doctor")
    (warning,) = result.warnings
    assert warning.code == "SESSION_NOT_FINISHED" and dead.token in warning.message
    assert f"toft sessions finish {dead.token}" in (warning.hint or "")
    assert rows(home)[dead.token]["status"] == "open"


# -- jobs: they outlive the kernel that started them -------------------------------------------


@pytest.fixture
def worker(process_watch) -> Iterator[processes.ProcessIdentity]:
    """A job's worker that still runs (a stand-in, ended after the test)."""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    watch = process_watch(proc.pid)
    started = processes.started_at(proc.pid)
    assert started is not None
    yield processes.ProcessIdentity(proc.pid, started)
    proc.kill()
    proc.wait(60)
    assert watch.gone_within(60)


def a_job(home: Path, dead: Dead, worker: processes.ProcessIdentity) -> catalog.JobRecord:
    """A running job of `dead`'s, its worker `worker`, its main gone: its run is the dead
    kernel's run in flight, its temp scope the dead kernel's."""
    job = job_record(
        temp=dead.temp,
        worker=worker,
        main=processes.ProcessIdentity(worker.pid, "a main long gone"),
        run_id=dead.run_id,
        operation="scratch.make",
        session=dead.token,
        started_by=dead.token,
        started_at=T0.isoformat(),
    )
    tenant = TenantContext.at(home, "acme")
    with catalog.SessionsCatalog.for_tenant(tenant) as cat:
        cat.job_started(job)
    return job


def holder(home: Path, job: catalog.JobRecord) -> str:
    """The session that holds `job` now."""
    with catalog.SessionsCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        now = cat.job(job.ticket_id)
    assert now is not None
    return now.session


def test_finish_hands_a_gone_sessions_running_jobs_to_the_finisher(home, me, worker):
    dead = dead_kernel(home)
    job = a_job(home, dead, worker)
    report = ok(me.dispatch("sessions.finish", token=dead.token))
    assert report["jobs_taken"] == [dead.run_id] and report["status"] == "finished"
    assert report["temp_discarded"] == [] and dead.temp.is_dir()  # it stays till the job ends
    assert report["runs_interrupted"] == 0 and run_status(me, dead.run_id) == "running"
    assert holder(home, job) == me.session_id
    listed = ok(me.dispatch("sessions.list"))
    (mine,) = [s for s in listed["sessions"] if s["token"] == me.session_id]
    assert [j["run_id"] for j in mine["jobs"]] == [job.run_id]
    assert dead.token not in {s["token"] for s in listed["sessions"]}
    # every sweep keeps it while the job runs: another session's, and the finisher's own close
    with session(home) as other:
        other.session_call("sessions.open").raise_for_error()
        swept = ok(other.session_call("storage.temp_sweep", session=other.session_id))
        assert dead.temp.name not in swept["discarded"]
    me.session_call("storage.temp_sweep", session=me.session_id, closing=True).raise_for_error()
    assert dead.temp.is_dir() and (dead.temp / "part.arrow").read_bytes() == b"ARROW1"


def test_a_session_no_record_names_takes_no_job_and_the_jobs_stay_listed(home, me, worker):
    """Ticket 30's review: a CLI command's session is not recorded, so a job handed to it
    would vanish from `sessions list`. Finished by one, the jobs stay with the finished
    session, which `sessions list` still shows with them, and `sessions doctor` notes them
    as held by no open session."""
    dead = dead_kernel(home)
    job = a_job(home, dead, worker)
    with session(home) as command:  # a CLI command's: it opens no record
        report = ok(command.dispatch("sessions.finish", token=dead.token))
    assert report["jobs_taken"] == [dead.run_id] and report["status"] == "finished"
    assert run_status(me, dead.run_id) == "running" and dead.temp.is_dir()
    assert holder(home, job) == dead.token
    listed = {s["token"]: s for s in ok(me.dispatch("sessions.list"))["sessions"]}
    assert listed[dead.token]["status"] == "finished" and not listed[dead.token]["current"]
    assert listed[dead.token]["jobs"] == [
        {"run_id": job.run_id, "operation": "scratch.make", "worker": "running"}
    ]
    assert listed[me.session_id]["jobs"] == []
    for dry_run in (True, False):
        notes = ok(me.dispatch("sessions.doctor", dry_run=dry_run))["notes"]
        (note,) = [n for n in notes if n["code"] == "JOB_UNHELD"]
        assert job.run_id in note["message"] and f"toft runs cancel {job.run_id}" in note["hint"]


def test_a_session_holding_a_running_job_never_expires(home, me, clock, worker):
    dead = dead_kernel(home)
    job = a_job(home, dead, worker)
    clock.passes(hours=13)
    listed = {s["token"]: s for s in ok(me.dispatch("sessions.list"))["sessions"]}
    assert listed[dead.token]["expired"] is False
    assert listed[dead.token]["jobs"] == [
        {"run_id": job.run_id, "operation": "scratch.make", "worker": "running"}
    ]
    assert listed[me.session_id]["jobs"] == []
    assert ok(me.dispatch("sessions.doctor"))["finished"] == []
    assert rows(home)[dead.token]["status"] == "open"
    resumed = ok(resume(me, dead.token))  # not SESSION_EXPIRED: its job holds it
    assert resumed["resumed"]["jobs_taken"] == [job.run_id]


def test_a_session_whose_job_ended_expires_as_any_other(home, me, clock):
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(60)
    dead = dead_kernel(home)
    a_job(home, dead, processes.ProcessIdentity(gone.pid, "a start long gone"))
    clock.passes(hours=13)
    listed = {s["token"]: s for s in ok(me.dispatch("sessions.list"))["sessions"]}
    assert listed[dead.token]["expired"] is True
    assert listed[dead.token]["jobs"][0]["worker"] == "gone"
    err(resume(me, dead.token), "SESSION_EXPIRED")
