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
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from toft import modules
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.locks import try_lock
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.session import Session
from toft.storage import MODULE as STORAGE
from toft.storage import handlers

from .conftest import MANAGING, PROBE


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


HELD: dict[str, threading.Event] = {}
SCRATCH = ModuleSpec("scratch", ModuleConfig, (Scratch, Hold))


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
