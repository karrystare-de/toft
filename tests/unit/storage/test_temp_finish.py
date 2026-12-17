"""`storage.temp_finish`: the sessions module finishing a session that is gone discards its
temp scopes, with no time limit, through the sweep's guarded delete. A session whose lock is
held (open here, or in another process) is SESSION_LIVE, and nothing of it is touched."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.ids import new_id
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import temp_locks

from .conftest import err, ok
from .test_temp import (
    PROBE,
    RUNTIMES,
    by,
    dispatcher,
    held_by_another_process,
    lock_of,
    make,
    maker,
    temp_rows,
)

SESSIONS = maker("sessions")  # the module that finishes sessions


def finisher(home: Path, *, archived: bool = False) -> Dispatcher:
    """A session's Dispatcher on acme with storage, a stand-in runtimes module (which makes
    temp scopes) and a stand-in sessions module (which finishes sessions)."""
    d = Dispatcher(TenantContext.at(home, "acme", archived=archived), {}, NullRunStore())
    for spec in (STORAGE, RUNTIMES, PROBE, SESSIONS):
        d.register(spec)
    return d


def finish(d: Dispatcher, session: str, who: str = "sessions"):
    return by(d, who, "storage.temp_finish", session=session)


def gone_session(home: Path, scopes: int = 2) -> tuple[str, list[dict]]:
    """A session that made temp scopes and ended without a sweep, as a dead kernel leaves
    one: its rows and folders stay, and the OS dropped its lock."""
    d = dispatcher(home)
    made = [make(d) for _ in range(scopes)]
    d.close()  # storage lets its lock go, as the OS does when the process dies
    return str(d.session_id), made


def test_it_discards_every_temp_scope_of_a_session_that_is_gone(home):
    gone, made = gone_session(home)
    with finisher(home) as d:
        mine = make(d)
        report = ok(finish(d, gone))
        assert sorted(report["discarded"]) == sorted(m["scope"] for m in made)
        assert report["left"] == [] and report["session"] == gone
        assert not any(Path(m["path"]).exists() for m in made)
        assert temp_rows(d) == [mine["scope"]]  # the finishing session's own stay
        assert not lock_of(home, gone).exists()  # its lock file goes too
        assert ok(finish(d, gone))["discarded"] == []  # finishing again finds nothing


def test_it_has_no_time_limit(home, monkeypatch):
    """The sweep when a session opens stops after about a second; finishing a session clears
    all it left, however long that takes."""
    from toft.storage import temp_sweep

    ticks = iter(range(0, 10_000, 5))  # every reading of the clock is 5 s later
    monkeypatch.setattr(temp_sweep, "clock", lambda: float(next(ticks)))
    gone, made = gone_session(home, scopes=3)
    with finisher(home) as d:
        report = ok(finish(d, gone))
    assert len(report["discarded"]) == 3 and not any(Path(m["path"]).exists() for m in made)


def test_a_session_open_in_this_process_is_session_live(home):
    with dispatcher(home) as other, finisher(home) as d:
        theirs = make(other)
        e = err(finish(d, other.session_id), "SESSION_LIVE")
        assert other.session_id in e.message and "this process" in e.message
        assert "toft sessions list" in e.hint
        assert Path(theirs["path"]).is_dir() and temp_rows(other) == [theirs["scope"]]


def test_a_session_open_in_another_process_is_session_live(home, tmp_path):
    gone, made = gone_session(home, scopes=1)
    with held_by_another_process(lock_of(home, gone), tmp_path / "ready"), finisher(home) as d:
        e = err(finish(d, gone), "SESSION_LIVE")
        assert "another process" in e.message
        assert Path(made[0]["path"]).is_dir()  # nothing of a live session is touched
    with finisher(home) as d:  # its process ended: it can be finished now
        assert ok(finish(d, gone))["discarded"] == [made[0]["scope"]]


def test_a_session_never_finishes_itself(home):
    with finisher(home) as d:
        mine = make(d)
        e = err(finish(d, d.session_id), "SESSION_CURRENT")  # the sessions module's code too
        assert "itself" in e.message and "s.close()" in e.hint
        assert Path(mine["path"]).is_dir()


def test_only_the_sessions_module_finishes_a_session(home):
    gone, made = gone_session(home, scopes=1)
    with finisher(home) as d:
        e = err(finish(d, gone, who="runtimes"), "SESSIONS_MODULE_ONLY")
        assert "runtimes" in e.message and "toft sessions finish" in e.hint
        e = err(d.session_call("storage.temp_finish", session=gone), "SESSIONS_MODULE_ONLY")
        assert err(d.dispatch("storage.temp_finish", session=gone), "CHILD_ONLY")
    assert Path(made[0]["path"]).is_dir()


@pytest.mark.parametrize("session", ["../x", "a/b", "", "not a session"])
def test_a_session_is_a_name_never_a_path(home, session):
    with finisher(home) as d:
        e = err(finish(d, session), "INVALID_PARAMS")
        assert session not in e.message or not session


def test_it_is_hidden_child_only_s0_unrecorded_and_runs_in_an_archived_tenant(home):
    gone, made = gone_session(home, scopes=1)
    with finisher(home, archived=True) as d:
        info = {o.name: o for o in d.operations()}["storage.temp_finish"]
        assert (info.hidden, info.child_only, info.safety_tier) == (True, True, "S0")
        result = finish(d, gone)
        assert result.status is Status.SUCCESS
    assert not Path(made[0]["path"]).exists()


def test_personal_read_from_a_tenant_session_finishes_nothing(home):
    d = Dispatcher(
        TenantContext.at(home, "personal", read_only=True), {}, NullRunStore(), session_id=new_id()
    )
    for spec in (STORAGE, SESSIONS):
        d.register(spec)
    with d:
        err(finish(d, new_id()), "PERSONAL_READ_ONLY")
    assert not (home / "tenants" / "personal" / "temp" / "sessions").exists()


def test_a_finish_that_takes_the_lock_drops_it(home):
    gone, _ = gone_session(home, scopes=1)
    with finisher(home) as d:
        ok(finish(d, gone))
        assert not temp_locks.held_here(lock_of(home, gone))
