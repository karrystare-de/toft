"""`storage.temp_take_over`: the session that finishes a job whose kernel is gone makes the
job's temp scope its own, so what the job staged there can be moved into place, and the scope
discarded. Only the runtimes module may, only for a job that ended, only a temp scope made
for it, and only from a session that is gone: its lock is held as the scope changes hands, so
of two sessions at once one has it."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.core.processes import ProcessIdentity, start_or_empty
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.sessions import MODULE as SESSIONS
from toft.sessions.catalog import JobStatus, SessionsCatalog
from toft.storage import MODULE as STORAGE

from ..conftest import job_record
from .conftest import err, ok
from .test_temp import (
    PROBE,
    RUNTIMES,
    by,
    catalog_rows,
    held_by_another_process,
    lock_of,
    make,
    sweep,
)

GONE = ProcessIdentity(os.getpid(), "a start long gone")  # its pid is another process's now


def session(home: Path, environment: str | None = None, *, archived: bool = False) -> Dispatcher:
    """A session's Dispatcher on acme with storage, the sessions module (its jobs) and two
    stand-ins, for the runtimes module and for one that has no jobs."""
    tenant = TenantContext.at(home, "acme", environment=environment, archived=archived)
    d = Dispatcher(tenant, {}, NullRunStore())
    for spec in (STORAGE, SESSIONS, RUNTIMES, PROBE):
        d.register(spec)
    return d


@pytest.fixture
def me(home) -> Iterator[Dispatcher]:
    """The session that finishes the job."""
    with session(home) as d:
        yield d


def left_job(home: Path, *, who: str = "runtimes", job: bool = True, **record: Any) -> Path:
    """The temp scope (its folder) of a job that ended after its kernel was killed: its
    session's lock is free, its row and folder stay, and its grant record still says it runs.
    `record` sets the rest of that; without `job` there is none."""
    with session(home) as d:
        folder = Path(make(d, who)["path"])
    (folder / "staged.txt").write_bytes(b"kept")
    if job:
        running = job_record(temp=folder, **{"worker": GONE, "main": GONE, **record})
        with SessionsCatalog.for_tenant(TenantContext.at(home, "acme")) as catalog:
            catalog.job_started(running)
    return folder


def end_job(home: Path, folder: Path) -> None:
    with SessionsCatalog.for_tenant(TenantContext.at(home, "acme")) as catalog:
        (job,) = [j for j in catalog.running_jobs() if j.temp_scope == folder.name]
        assert catalog.job_ended(job.ticket_id, JobStatus.DONE)


def take_over(d: Dispatcher, folder: Path, who: str = "runtimes") -> ExecutionResult:
    return by(d, who, "storage.temp_take_over", scope=folder.name)


def owners(home: Path) -> dict[str, str]:
    return {row["name"]: row["session_id"] for row in catalog_rows(home)}


def test_the_scope_of_a_gone_session_s_job_becomes_this_session_s(home, me):
    folder = left_job(home)
    gone = owners(home)[folder.name]
    report = ok(take_over(me, folder))
    assert report == {"scope": folder.name, "taken": True, "from_session": gone}
    assert owners(home) == {folder.name: me.session_id}
    assert not lock_of(home, gone).exists()  # held only while the scope changed hands
    end_job(home, folder)  # from here no sweep keeps it as a running job's
    with session(home) as other:
        assert ok(sweep(other))["discarded"] == []  # its session is open: this one
    assert (folder / "staged.txt").read_bytes() == b"kept"
    assert ok(by(me, "runtimes", "storage.temp_discard", scope=folder.name))["discarded"] is True
    assert not folder.exists() and owners(home) == {}


def test_taking_it_over_again_changes_nothing(home, me):
    folder = left_job(home)
    ok(take_over(me, folder))
    report = ok(take_over(me, folder))
    assert (report["taken"], report["from_session"]) == (True, me.session_id)
    assert owners(home) == {folder.name: me.session_id}


def test_a_scope_whose_taker_died_too_is_taken_from_it(home, me):
    folder = left_job(home)
    with session(home) as first:
        ok(take_over(first, folder))
    assert ok(take_over(me, folder))["from_session"] == first.session_id
    assert owners(home) == {folder.name: me.session_id}


def test_a_scope_that_is_gone_is_no_error(home, me):
    folder = left_job(home)
    end_job(home, folder)
    with session(home) as other:
        assert ok(sweep(other))["discarded"] == [folder.name]
    report = ok(take_over(me, folder))
    assert report["taken"] is False and report["note"] == "it was gone already"


def test_a_live_session_s_scope_is_refused(home, me, tmp_path):
    """Whatever its job's record says: a lock somebody holds is a session that is open."""
    folder = left_job(home)
    owner = owners(home)[folder.name]
    with held_by_another_process(lock_of(home, owner), tmp_path / "ready"):
        e = err(take_over(me, folder), "SESSION_LIVE")
        assert owner in e.message and "another process" in e.message
    with session(home) as here:
        mine = Path(make(here)["path"])
        with SessionsCatalog.for_tenant(me.tenant) as catalog:
            catalog.job_started(job_record(temp=mine, worker=GONE))
        assert "this process" in err(take_over(me, mine), "SESSION_LIVE").message
        assert owners(home) == {folder.name: owner, mine.name: here.session_id}
    assert folder.is_dir()


def test_a_second_session_at_the_same_time_is_refused(home, me):
    folder = left_job(home)
    with session(home) as other:
        ok(take_over(other, folder))
        e = err(take_over(me, folder), "SESSION_LIVE")
        assert str(other.session_id) in e.message
        assert owners(home) == {folder.name: other.session_id}


def test_of_many_sessions_at_once_one_has_it(home):
    folders = [left_job(home) for _ in range(5)]
    sessions = [session(home) for _ in range(4)]
    start = threading.Barrier(len(sessions))
    got: dict[str, list[str]] = {f.name: [] for f in folders}

    def take_all(d: Dispatcher) -> None:
        start.wait(60)
        for folder in folders:
            res = take_over(d, folder)
            if res.ok:
                got[folder.name].append(str(d.session_id))
            else:
                err(res, "SESSION_LIVE")

    with ThreadPoolExecutor(len(sessions)) as threads:
        done = [threads.submit(take_all, d) for d in sessions]
    try:
        assert [d.exception() for d in done] == [None] * len(sessions)
        assert {name: [owner] for name, owner in owners(home).items()} == got
    finally:
        for d in sessions:
            d.close()


def test_the_scope_of_a_job_that_still_runs_is_refused(home, me):
    running = ProcessIdentity(os.getpid(), start_or_empty(os.getpid()))
    for processes in ({"worker": running}, {"main": running}):
        folder = left_job(home, **processes)
        before = owners(home)
        e = err(take_over(me, folder), "JOB_NOT_ENDED")
        assert folder.name in e.message and "toft sessions list" in e.hint
        assert owners(home) == before


def test_a_scope_no_ended_job_has_is_refused(home, me):
    """No job at all, one another session ended meanwhile, or one of another environment."""
    err(take_over(me, left_job(home, job=False)), "JOB_NOT_ENDED")
    ended = left_job(home)
    end_job(home, ended)
    err(take_over(me, ended), "JOB_NOT_ENDED")
    prod = left_job(home, environment="prod")
    err(take_over(me, prod), "JOB_NOT_ENDED")
    with session(home, "prod") as there:
        assert ok(take_over(there, prod))["taken"] is True


def test_a_scope_made_for_another_module_is_refused(home, me):
    folder = left_job(home, who="probe")
    before = owners(home)
    e = err(take_over(me, folder), "SCOPE_OWNED")
    assert "probe" in e.message
    assert owners(home) == before


def test_only_the_runtimes_module_takes_one_over(home, me):
    folder = left_job(home)
    before = owners(home)
    e = err(take_over(me, folder, who="probe"), "NOT_FOR_CALLER")
    assert "runtimes" in e.message
    err(me.dispatch("storage.temp_take_over", scope=folder.name), "CHILD_ONLY")
    err(me.session_call("storage.temp_take_over", scope=folder.name), "CHILD_ONLY")
    assert owners(home) == before


def test_it_is_hidden_s0_and_unrecorded_and_runs_in_an_archived_tenant(home):
    folder = left_job(home)
    with session(home, archived=True) as d:
        info = {o.name: o for o in d.operations()}["storage.temp_take_over"]
        assert (info.hidden, info.child_only, info.safety_tier) == (True, True, "S0")
        assert ok(take_over(d, folder))["taken"] is True


def test_personal_read_from_a_tenant_takes_it_in_the_session_s_own_tenant(home):
    """A read of personal's makes its temp scope in the session's tenant, so its job's is
    taken over there; personal's own temp, which this session only reads, is never touched."""
    folder = left_job(home, tenant="personal")
    acme = TenantContext.at(home, "acme")
    reader = TenantContext.at(home, "personal", read_only=True, temp_home=acme)
    with Dispatcher(reader, {}, NullRunStore()) as d:
        for spec in (STORAGE, SESSIONS, RUNTIMES):
            d.register(spec)
        assert ok(take_over(d, folder))["taken"] is True
        assert owners(home) == {folder.name: d.session_id}
    with Dispatcher(TenantContext.at(home, "personal", read_only=True), {}, NullRunStore()) as d:
        for spec in (STORAGE, SESSIONS, RUNTIMES):
            d.register(spec)
        err(take_over(d, folder), "PERSONAL_READ_ONLY")
