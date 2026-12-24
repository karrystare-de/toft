"""An S0 runtime call through `s.personal`, in a tenant's session with real workers: it runs in
the tenant's own runtime, and all that toft keeps of it is the tenant's. Nothing of personal's
is written, used by the job or named in its ticket."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from toft import session as session_module
from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher
from toft.dispatch.jobs import UNSENT_FILE
from toft.runtimes import executor
from toft.session import Session
from toft.sessions.catalog import JobRecord
from toft.testing import add_profile, ok, tenant_command

from .executor_helpers import WAIT_S
from .kernels import HELD_WORKER, SLOW_WORKER, Kernel, session, specs
from .test_collected_files import NOTHING, jobs, left_in_temp, run_of, until
from .test_killed_kernels import the_run

with_and_without = pytest.mark.parametrize(
    "personal", ["with a runtime", "without a runtime"], indirect=True
)


@pytest.fixture
def personal(request, create) -> Iterator[None]:
    """acme, with no runtime yet, and personal with one, or without; the test must leave
    personal's folder as it is."""
    create("acme")
    with session("personal") as p:
        ok(p.dispatch("storage.create", scope="raw", classification="internal"))
        if getattr(request, "param", "with a runtime") == "with a runtime":
            assert ok(p.dispatch("echo.say", text="mine")).report["installed"] == "echo"
    before = held()
    yield
    assert held() == before


def held(name: str = "personal") -> dict[str, bytes]:
    """Each file and folder of the level, and what it holds. Reading a catalog may leave the WAL
    file's `-wal` and `-shm` beside it."""
    root = toft_home() / "tenants" / name
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else b""
        for path in root.rglob("*")
        if not path.name.endswith(("-wal", "-shm"))
    }


def refused(result: ExecutionResult, code: str) -> Any:
    (error,) = result.errors
    assert error.code == code, error
    assert error.hint
    return error


def runtimes(level: Any) -> list[str]:
    return [r["name"] for r in ok(level.dispatch("runtimes.list")).report["runtimes"]]


# -- it runs, in the tenant's own runtime ----------------------------------------------------------


@with_and_without
def test_it_runs_in_the_tenant_s_own_runtime(personal):
    with session() as s:
        first = ok(s.personal.dispatch("echo.say", text="hi")).report
        assert (first["text"], first["runtime"], first["installed"]) == ("hi", "default", "echo")
        assert runtimes(s) == ["default"]
        second = ok(s.personal.dispatch("echo.nested", text="again")).report
        assert (second["said"], second.get("installed", "")) == ("again", "")  # it was there
        assert ok(s.dispatch("echo.say", text="own")).report["runtime"] == "default"
        assert left_in_temp() == NOTHING and jobs() == []


def test_its_history_is_the_tenant_s_alone(personal):
    with session() as s:
        done = ok(s.personal.dispatch("echo.say", text="hi"))
        run = ok(s.dispatch("runs.show", run_id=done.run_id)).report
        assert (run["status"], run["tenant"], run["level"]) == ("success", "personal", "personal")
        assert run["result"]["report"]["runtime"] == "default"
        # what it did for it, its runtime made and its worker started, is the tenant's own work
        steps = {(child["operation"], child["level"]) for child in run["children"]}
        assert {("storage.create", "tenant"), ("storage.env_spawn", "tenant")} <= steps
        assert {level for _, level in steps} == {"tenant"}
        theirs = ok(s.personal.dispatch("runs.list", limit=100)).report["runs"]
        assert theirs and done.run_id not in [r["run_id"] for r in theirs]


def test_its_cursor_is_stepped_and_closed_through_the_session(personal):
    with session() as s:
        opened = ok(s.personal.dispatch("echo.fetch_many", n=5, batch=2, size=2))
        assert opened.value.num_rows == 2
        cursor = opened.report["cursor"]
        assert ok(s.next_batch(cursor)).value.num_rows == 2
        assert ok(s.close_cursor(cursor)).report["closed"] == 1
        ok(s.personal.dispatch("echo.fetch_many", n=5, batch=2, size=2))  # left open
    assert left_in_temp() == NOTHING


@with_and_without
def test_explain_names_the_tenant_s_runtime(personal):
    asked = {"operation": "echo.say", "params": {"text": "hi"}}
    with session() as s:
        seen = ok(s.personal.dispatch("runtimes.explain", **asked)).report
        assert seen["runtime"] == "default" and "create runtime default" in seen["would"]
        assert runtimes(s) == []  # it changed nothing
        ok(s.dispatch("echo.say", text="own"))
        seen = ok(s.personal.dispatch("runtimes.explain", **asked)).report
        assert seen["would"] == "use runtime default"


@pytest.mark.parametrize("record", [True, False])
def test_an_outside_file_is_staged_in_the_tenant_s_temp_scope(personal, tmp_path, record):
    """toft's scratch for a call is no write to personal, in a session that keeps no record of
    itself too: both of its levels use one temp scope."""
    (tmp_path / "rows.csv").write_text("id\n1\n2\n", encoding="utf-8")
    with session(record=record) as s:
        got = s.personal.dispatch("files.fetch_all", outside=str(tmp_path / "rows.csv"))
        assert ok(got).value.num_rows == 2


# -- it writes nothing, and its job has nothing of personal's --------------------------------------


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("echo.register", {"name": "x"}),
        ("echo.fetch_all", {"n": 1, "register": "x"}),  # an S0 call whose plan names a write
        ("echo.fetch_all", {"n": 1, "to": "lake.t"}),
    ],
)
def test_what_it_plans_to_write_is_refused(personal, operation, params):
    with session() as s:
        refused(s.personal.dispatch(operation, **params), "PERSONAL_READ_ONLY")
        assert runtimes(s) == [] and left_in_temp() == NOTHING and jobs() == []


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("echo.ask_path", {"scope": "raw"}),
        ("echo.secret", {"profile": "erp"}),
        ("files.fetch_all", {"scope": "raw", "name": "a.csv"}),
        ("dataset.stats", {"table": "shared.countries"}),  # the Lakes screen's two jobs
        ("dataset.check", {"table": "shared.countries"}),
    ],
)
def test_a_job_that_needs_something_of_personal_s_is_refused(personal, operation, params):
    """Copy to use: a tenant's job has only the tenant's own things, so no ticket carries a path,
    a setting or a secret of personal's."""
    with session() as s:
        error = refused(s.personal.dispatch(operation, **params), "PERSONAL_NOT_COPIED")
        assert "tenants" not in f"{error.message} {error.hint}"  # no path of personal's
        assert operation in error.message and "personal session" in error.hint
        assert runtimes(s) == [] and left_in_temp() == NOTHING and jobs() == []
        asked = {"operation": operation, "params": params}
        explained = s.personal.dispatch("runtimes.explain", **asked)
        refused(explained, "PERSONAL_NOT_COPIED")  # as the call would be


def test_personal_s_own_session_uses_its_own_things(create):
    create("acme")
    with session("personal") as p:
        ok(p.dispatch("storage.create", scope="raw", classification="internal"))
        add_profile(p, "erp", "echo", secret="MRKerp-5ecret")
        assert ok(p.personal.dispatch("echo.ask_path", scope="raw"))
        assert ok(p.personal.dispatch("echo.secret", profile="erp")).report["length"] == 13
        assert runtimes(p) == ["default"]


# -- a kernel killed -------------------------------------------------------------------------------


@with_and_without
@pytest.mark.parametrize("step", ["unrecorded", "unsent"])
def test_a_kernel_killed_as_its_job_starts_leaves_nothing(personal, step, process_watch):
    kernel = Kernel(process_watch, "echo.say", reads_personal=True, halts=step, text="hi")
    workers = kernel.workers()
    assert len(left_in_temp()[0]) == 1  # its temp scope, in acme
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    with session() as s:
        assert the_run(s, "echo.say")["status"] == "interrupted"
        assert left_in_temp() == NOTHING and jobs() == []


def test_a_kernel_killed_as_its_job_runs_leaves_it_to_the_tenant_s_next_session(
    personal, process_watch
):
    call = {"operation": "echo.nested", "text": "hi"}
    kernel = Kernel(process_watch, reads_personal=True, worker=HELD_WORKER, **call)

    def running() -> list[JobRecord]:
        assert kernel.said is None, kernel.said
        return [j for j in jobs() if not (Path(j.temp_folder) / UNSENT_FILE).exists()]

    (job,) = until(running, "the job never began")
    worker = process_watch(job.pid)
    kernel.kill()
    (Path(job.temp_folder) / "begin").touch()
    assert worker.gone_within(WAIT_S)
    with session() as s:
        run = run_of(s, job)
        assert (run["status"], run["level"]) == ("success", "personal")
        assert run["result"]["report"]["runtime"] == "default"
        (said,) = [c for c in run["children"] if c["operation"] == "echo.say"]
        assert said["level"] == "personal"  # what ran in the worker, as while its kernel lives
        assert left_in_temp() == NOTHING and jobs() == []


# -- an archived tenant ----------------------------------------------------------------------------


def test_an_archived_tenant_s_runtime_is_used_when_it_is_ready(personal):
    modules = specs()
    with session(modules=modules) as s:
        ok(s.dispatch("echo.say", text="own"))
    tenant_command("tenant.archive", name="acme")
    with session(modules=modules) as s:
        assert ok(s.personal.dispatch("echo.say", text="hi")).report["text"] == "hi"


def test_an_archived_tenant_makes_no_runtime_for_it(personal):
    tenant_command("tenant.archive", name="acme")
    with session() as s:
        error = refused(s.personal.dispatch("echo.say", text="hi"), "TENANT_ARCHIVED")
        assert "acme" in error.message
        assert runtimes(s) == []


# -- the session around it -------------------------------------------------------------------------


@contextmanager
def slow_read(
    s: Session, ends: type[BaseException] | None = None
) -> Iterator[list[ExecutionResult]]:
    """A read at personal, in another thread, whose worker waits as the block runs; its result
    once the block is done, or none when it `ends` with that error."""
    said: list[ExecutionResult] = []

    def read() -> None:
        with pytest.raises(ends) if ends else contextlib.nullcontext():
            said.append(s.personal.dispatch("echo.say", text="hi"))

    call = threading.Thread(target=read)
    call.start()
    (job,) = until(jobs, "the job never started")
    try:
        yield said
    finally:
        (Path(job.temp_folder) / "begin").touch()
        call.join(WAIT_S)


@pytest.mark.parametrize("change", ["environment", "close"])
def test_a_session_left_as_one_runs_waits_for_it(personal, change):
    """The tenant's Dispatcher, whose runtime it uses, and its temp scope stay until it ends."""
    s = session(worker=SLOW_WORKER)
    with slow_read(s) as said:
        s.close() if change == "close" else s.use(environment="uat")
        assert len(left_in_temp()[0]) == 1
    assert ok(said[0]).report["text"] == "hi"
    s.close()
    assert left_in_temp() == NOTHING and jobs() == []


@pytest.mark.parametrize("change", ["environment", "close"])
def test_a_session_left_as_the_runtime_is_made_for_one_waits_for_it(personal, monkeypatch, change):
    """Before there is a job to be seen: the call uses the tenant's Dispatcher meanwhile."""
    making, go = threading.Event(), threading.Event()
    ensure = executor.ensure_runtime

    def held_back(*args: Any, **kwargs: Any) -> Any:
        making.set()
        assert go.wait(WAIT_S)
        return ensure(*args, **kwargs)

    monkeypatch.setattr(executor, "ensure_runtime", held_back)
    s, said = session(), list[ExecutionResult]()
    call = threading.Thread(target=lambda: said.append(s.personal.dispatch("echo.say", text="hi")))
    call.start()
    try:
        assert making.wait(WAIT_S)
        s.close() if change == "close" else s.use(environment="uat")
    finally:
        go.set()
        call.join(WAIT_S)
    assert ok(said[0]).report["text"] == "hi"
    s.close()
    assert left_in_temp() == NOTHING and jobs() == []


def test_a_closed_session_ends_its_tenant_s_part_last_and_whatever_happens(personal, monkeypatch):
    """What personal's Dispatcher closes still uses the tenant's temp scope; and a Ctrl-C there
    leaves no part of the session open."""
    s = session(worker=SLOW_WORKER)
    own, close_cursors, still_open = s._own, session_module._close_cursors, list[bool]()

    def pressed(dispatcher: Dispatcher) -> None:
        close_cursors(dispatcher)
        if dispatcher is not own:
            still_open.append(own in s._running)
            raise KeyboardInterrupt

    with slow_read(s, ends=KeyboardInterrupt):
        ok(s.personal.dispatch("storage.list"))
        s.close()
        monkeypatch.setattr(session_module, "_close_cursors", pressed)
    assert still_open == [True]
    assert not s._running and not s._retired
    assert left_in_temp() == NOTHING and jobs() == []


def test_only_the_executor_s_module_acts_in_the_session_s_tenant(create):
    """Any other could change the tenant from a read of personal's."""
    create("acme")
    with session() as s:
        ok(s.personal.dispatch("storage.list"))
        reader = s._reader
        assert isinstance(reader, Dispatcher)
        context = reader._context("storage")
        with pytest.raises(HandlerError) as raised, context.at_home():
            pass
        assert raised.value.code == "NOT_EXECUTOR"
        with reader._context("runtimes").at_home() as home:
            assert home.tenant == TenantContext.at(toft_home(), "acme")
