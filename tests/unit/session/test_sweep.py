"""A session sweeps its tenant's temp scopes when it opens and when it closes: the temp
scopes of sessions that are gone, and its own when it closes. Another process's open session
keeps its own, and a sweep that fails never stops the session."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa
import pytest

from toft import modules
from toft.contracts import ExecutionResult
from toft.core.ids import new_id
from toft.core.locks import try_lock
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import (
    Dispatcher,
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
)
from toft.session import Session
from toft.storage import MODULE as STORAGE
from toft.storage import handlers

from .conftest import MANAGING, PROBE, on_windows


@dataclass(frozen=True, kw_only=True)
class ScratchParams(Params):
    files: int = field(default=1, metadata={"help": "How many files to write in it."})


class Scratch(Handler):
    """Makes a temp scope for its session and writes in it, as a call that needs one does."""

    name = "scratch.make"
    module = "scratch"
    params_cls = ScratchParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        made = self.context.dispatch(
            "storage.temp_create",
            purpose="scratch.make",
            session=self.context.dispatcher.session_id,
        )
        for i in range(request.params.files):
            (made.value / f"part-{i}.arrow").write_bytes(b"ARROW1")
        return Outcome(report=made.report)


@dataclass(frozen=True, kw_only=True)
class HoldParams(Params):
    discard: bool = field(default=True, metadata={"help": "Discard its temp scope at the end."})


class Hold(Handler):
    """A long call: makes a temp scope, writes in it, waits for the test (`HELD`), writes in
    it again, and discards it unless told not to."""

    name = "scratch.hold"
    module = "scratch"
    params_cls = HoldParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="hold", session=session)
        (made.value / "before.arrow").write_bytes(b"ARROW1")
        HELD["started"].set()
        assert HELD["go"].wait(30), "the test never let the call go on"
        (made.value / "after.arrow").write_bytes(b"ARROW1")  # its temp scope is still there
        if not request.params.discard:
            return Outcome(report=made.report)
        gone = self.context.dispatch("storage.temp_discard", scope=made.report["scope"])
        return Outcome(report={**made.report, "discarded": gone.report["discarded"]})


class Rows(FetchHandler):
    """Rows read in main out of a temp scope, which goes when their cursor is closed."""

    module = "scratch"
    source_cls = Params
    runs_in = "main"

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        session = context.dispatcher.session_id
        made = context.dispatch("storage.temp_create", purpose="rows", session=session)
        (made.value / "part-0.arrow").write_bytes(b"ARROW1")
        try:
            for n in range(9):
                yield pa.record_batch({"id": pa.array([n], pa.int64())})
        finally:
            context.dispatch("storage.temp_discard", scope=made.report["scope"], check=False)


HELD: dict[str, threading.Event] = {}
SCRATCH = ModuleSpec("scratch", FetchConfig, (Scratch, Hold, *Rows.verbs()))


@pytest.fixture(autouse=True)
def scratch(monkeypatch, probe) -> ModuleSpec:
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, SCRATCH), raising=False)
    monkeypatch.setitem(HELD, "started", threading.Event())
    monkeypatch.setitem(HELD, "go", threading.Event())
    return SCRATCH


def temp_of(home: Path) -> Path:
    return home / "tenants" / "acme" / "temp"


def scopes_in(home: Path) -> list[str]:
    folder = temp_of(home) / "scopes"
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def left_by_a_session_that_ended(home: Path) -> str:
    """A temp scope whose session ended without a sweep, as a crash leaves one."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(SCRATCH)
        return str(d.dispatch("scratch.make").raise_for_error().report["scope"])


def test_a_session_sweeps_when_it_opens_and_when_it_closes(home):
    gone = left_by_a_session_that_ended(home)
    with Session("acme") as s:
        assert scopes_in(home) == []  # the ended session's, swept when this one opened
        mine = s.dispatch("scratch.make", files=3).raise_for_error().report["scope"]
        lock = temp_of(home) / "sessions" / f"{s._own.session_id}.lock"
        assert scopes_in(home) == [mine] and lock.is_file()
        assert try_lock(lock) is None  # held while the session is open
    assert scopes_in(home) == [] and not lock.exists()  # its own, swept when it closed
    assert gone != mine


# -- a file that another program has open ----------------------------------------------------------


@on_windows
def test_what_a_gone_session_left_open_is_waited_for_by_nobody(home, opened, no_time):
    """Not at a start, nor at an end: each command of a day opens a session and closes it, and an
    open file stays open for as long. What stays is the next sweep's."""
    left = [left_by_a_session_that_ended(home) for _ in range(6)]
    let_go = [opened(scope) for scope in left]
    for records in (True, False):  # a notebook's or script's, and a command's
        with Session("acme", record=records) as s:
            assert no_time.waited == 0
            s.dispatch("scratch.make").raise_for_error()
        assert no_time.waited == 0 and scopes_in(home) == sorted(left)
    for close in let_go:
        close()
    with Session("acme"):
        assert scopes_in(home) == []


@on_windows
def test_what_no_row_and_no_session_owns_is_waited_for_by_nobody_too(home, opened, no_time):
    """A folder that no row knows, a gone session's lock that another program has for itself, and
    the note of what an earlier sweep left."""
    import _winapi

    left_by_a_session_that_ended(home)
    folder = temp_of(home) / "scopes" / new_id().lower()
    folder.mkdir()
    (folder / "part-0.arrow").touch()
    lock, backlog = temp_of(home) / f"sessions/{new_id()}.lock", temp_of(home) / "backlog"
    for file in (lock, backlog):
        file.parent.mkdir(exist_ok=True)
        file.touch()
    let_go = opened(folder.name)
    held = [
        _winapi.CreateFile(str(f), _winapi.GENERIC_READ, 0, 0, 3, 0, 0) for f in (lock, backlog)
    ]
    for _ in range(2):
        with Session("acme"):
            pass
        assert no_time.waited == 0 and scopes_in(home) == [folder.name]
    let_go()
    for handle in held:
        _winapi.CloseHandle(handle)
    with Session("acme"):
        assert scopes_in(home) == [] and not lock.exists() and not backlog.exists()


@on_windows
def test_a_session_s_own_are_waited_for_once_at_its_end(home, opened, no_time):
    left = left_by_a_session_that_ended(home)
    opened(left)
    with Session("acme") as s:
        mine = [s.dispatch("scratch.make").raise_for_error().report["scope"] for _ in range(6)]
        for scope in mine:
            opened(scope)
        assert no_time.waited == 0
    assert 1.9 < no_time.waited < 2.1
    assert scopes_in(home) == sorted([left, *mine])


@on_windows
def test_what_is_held_for_a_moment_at_its_end_goes(home, opened, no_time):
    with Session("acme") as s:
        no_time.then = opened(s.dispatch("scratch.make").raise_for_error().report["scope"])
    assert 0 < no_time.waited < 0.1 and scopes_in(home) == []


@on_windows
def test_a_session_that_ends_with_its_last_call_has_the_same_bound(home, opened, no_time):
    """Another thread's call goes on as it is closed, so that thread ends it."""
    with Session("acme") as s:
        for _ in range(3):
            opened(s.dispatch("scratch.make").raise_for_error().report["scope"])
        call = threading.Thread(target=s.dispatch, args=("scratch.hold",))
        call.start()
        assert HELD["started"].wait(30)
    assert no_time.waited == 0
    HELD["go"].set()
    call.join(30)
    assert 1.9 < no_time.waited < 2.1 and len(scopes_in(home)) == 3


@on_windows
@pytest.mark.parametrize("ends", ["as it is closed", "with its last call"])
def test_its_open_cursors_have_the_same_bound(home, opened, no_time, ends):
    """Each gives back a temp scope that is held, and the sweep comes to them all once more."""
    with Session("acme") as s:
        for _ in range(2):
            assert not s.dispatch("scratch.fetch_many", size=1).raise_for_error().report["done"]
        for scope in scopes_in(home):
            opened(scope)
        call = threading.Thread(target=s.dispatch, args=("scratch.hold",))
        if ends == "with its last call":
            call.start()
            assert HELD["started"].wait(30)
    if ends == "with its last call":
        assert no_time.waited == 0
        HELD["go"].set()
        call.join(30)
    assert 1.9 < no_time.waited < 2.1 and len(scopes_in(home)) == 2


@on_windows
def test_a_start_still_waits_for_a_catalog_that_may_not_be_written_for_a_moment(home, no_time):
    """As another toft moves it into its place, or a backup program reads it. SQLite would open it
    to read only, say nothing, and refuse each write to come."""
    import _winapi

    left_by_a_session_that_ended(home)
    catalog, share_read = str(home / "tenants/acme/catalogs/storage.sqlite"), 1
    held = [_winapi.CreateFile(catalog, _winapi.GENERIC_READ, share_read, 0, 3, 0, 0)]
    no_time.then = lambda: _winapi.CloseHandle(held.pop()) if held else None
    with Session("acme"):
        assert held == [] and scopes_in(home) == []


@on_windows
def test_a_sweep_has_one_bound_for_all_of_its_session_s_scopes(home, opened, no_time):
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore(), session_id=new_id()) as d:
        d.register(STORAGE)
        d.register(SCRATCH)
        for _ in range(3):
            opened(d.dispatch("scratch.make").raise_for_error().report["scope"])
        d.session_call("storage.temp_sweep", session=d.session_id, closing=True).raise_for_error()
    assert 1.9 < no_time.waited < 2.1 and len(scopes_in(home)) == 3


def test_a_cli_session_sweeps_too(home):
    left_by_a_session_that_ended(home)
    with Session("acme", record=False):
        assert scopes_in(home) == []


def test_completion_sweeps_nothing(home):
    gone = left_by_a_session_that_ended(home)
    with Session("acme", record=False, runs=False):
        pass
    assert scopes_in(home) == [gone]


@pytest.mark.parametrize("discards", [True, False])
def test_closing_never_sweeps_a_temp_scope_in_the_middle_of_a_call(home, discards):
    """A session closed while a call of its own runs on another thread keeps that call's temp
    scope and its lock until the call ends; then the call's own discard, or the closing sweep
    that waited for it, removes it."""
    s = Session("acme")
    lock = temp_of(home) / "sessions" / f"{s._own.session_id}.lock"
    out: dict[str, ExecutionResult] = {}
    call = threading.Thread(
        target=lambda: out.update(r=s.dispatch("scratch.hold", discard=discards))
    )
    call.start()
    try:
        assert HELD["started"].wait(30)
        s.close()
        (scope,) = scopes_in(home)  # the running call's: never swept in its middle
        assert try_lock(lock) is None  # the session's lock, held until the call ends
    finally:
        HELD["go"].set()
        call.join(30)
    result = out["r"].raise_for_error()
    assert result.report["scope"] == scope and result.report.get("discarded", True)
    assert scopes_in(home) == [] and not lock.exists()


def test_a_new_environment_keeps_the_sessions_lock_and_its_temp_scopes(home):
    with Session("acme") as s:
        mine = s.dispatch("scratch.make").raise_for_error().report["scope"]
        lock = temp_of(home) / "sessions" / f"{s._own.session_id}.lock"
        s.use(environment="dev")
        assert scopes_in(home) == [mine] and try_lock(lock) is None  # still held
    assert scopes_in(home) == [] and not lock.exists()


def test_a_tenant_switch_sweeps_the_old_tenants_session(create):
    home = create("acme", "beta")
    s = Session("acme")
    s._own.dispatch("scratch.make").raise_for_error()  # internals: a call would fix the tenant
    assert len(scopes_in(home)) == 1
    s.use(tenant="beta")
    assert scopes_in(home) == []
    s.close()


OTHER = """
import sys
from pathlib import Path
from toft.core.config import ModuleConfig
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome
from toft.storage import MODULE


class Scratch(Handler):
    name = "scratch.make"
    module = "scratch"
    safety_tier = "S0"

    def on_handle(self, request):
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="p", session=session)
        (made.value / "part.arrow").write_bytes(b"ARROW1")
        return Outcome(report=made.report)


with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
    d.register(MODULE)
    d.register(ModuleSpec("scratch", ModuleConfig, (Scratch,)))
    made = d.dispatch("scratch.make").raise_for_error()
    Path(sys.argv[1]).write_text(made.report["scope"], encoding="utf-8")
    sys.stdin.read()  # its session is open until the test says so
"""


def test_another_process_s_open_session_keeps_its_temp_scopes(home, tmp_path):
    ready = tmp_path / "ready"
    env = {**os.environ, "TOFT_HOME": str(home)}
    proc = subprocess.Popen(
        [sys.executable, "-c", OTHER, str(ready)],
        env=env,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        while not ready.exists() or not ready.read_text(encoding="utf-8"):
            assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
            assert time.monotonic() < deadline, "the other process did not start"
            time.sleep(0.05)
        theirs = ready.read_text(encoding="utf-8")
        with Session("acme"):
            assert scopes_in(home) == [theirs]  # its session holds its lock: it stays
        assert scopes_in(home) == [theirs]
    finally:
        _, errs = proc.communicate(timeout=60)  # closes its stdin: its session ends
    assert proc.returncode == 0, errs
    with Session("acme"):  # that session ended without a sweep: this one sweeps it
        assert scopes_in(home) == []


def test_a_failing_sweep_never_stops_the_session(home, monkeypatch):
    tried: list[str] = []

    def broken(self, context):
        tried.append(self.name)
        raise RuntimeError("storage is broken")

    monkeypatch.setattr(handlers.TempSweep, "on_init", broken)
    with Session("acme") as s:
        assert s.dispatch("probe.look").ok  # its sweep failed: it opened all the same
        assert tried == ["storage.temp_sweep"]
    assert tried == ["storage.temp_sweep"] * 2  # it closed all the same after the second


def test_what_stays_is_the_doctors_to_report_not_every_commands(home, monkeypatch, caplog):
    def refused(self, *args, **kwargs):
        raise PermissionError(13, "the OS's own words")

    with caplog.at_level(logging.DEBUG), monkeypatch.context() as m:
        with Session("acme") as s:
            m.setattr(ScopedPath, "unlink", refused)
            mine = s.dispatch("scratch.make").raise_for_error().report["scope"]
        assert scopes_in(home) == [mine]  # its closing sweep could not remove it
    loud = [r for r in caplog.records if r.levelno > logging.DEBUG]
    assert loud == []  # a warning would reach the stderr of every CLI command
    with Session("acme", record=False, runs=False) as s:  # sweeps nothing
        found = s.dispatch("storage.doctor")
        assert [w.code for w in found.warnings] == ["TEMP_ACCESS_DENIED"]
        assert mine in found.warnings[0].message
    with Session("acme"):  # free now: the next session's sweep removes it
        assert scopes_in(home) == []
