"""The files of a job whose kernel was killed (ticket 104): the session that finishes the job
takes over its temp scope first, so what the job staged reaches the scope the call named,
judged as a live job's would have been, and the temp scope is gone after.

The first tests kill a real process, a whole session of its own, while its real worker runs
(`kernels.Kernel`). The rest leave a job as such a kernel does (`toft.testing.killed_mid_job`),
to change something before the next session finishes it (`finish_left_jobs`)."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import signal
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft import testing
from toft.cli.main import main
from toft.contracts import ExecutionResult, RuntimeResult, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import FILES
from toft.core.processes import Liveness, liveness
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore, Outcome, RuntimeCall, apply, finishing
from toft.dispatch.apply import Progress, apply_result
from toft.dispatch.jobs import LOG_FILE, RESULT_FILE
from toft.runtimes.jobs import MAX_TRIES, keep_effects, take_end
from toft.session import Session
from toft.sessions import MODULE as SESSIONS
from toft.sessions import catalog as sessions_catalog
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog
from toft.storage import MODULE as STORAGE
from toft.storage import temp
from toft.storage.catalog import StorageCatalog
from toft.storage.temp_folders import SCOPES
from toft.testing import (
    RemoteBox,
    ctrl_c_at,
    finish_left_jobs,
    inline_session,
    killed_mid_job,
    ok,
    on_each_move,
    tenant_command,
)

from ..storage.test_temp import RUNTIMES, by
from .executor_helpers import WAIT_S
from .kernels import Died, Kernel, collector_killed_before, dying, pressed, session, stopped


def tenant(name: str = "acme") -> TenantContext:
    return TenantContext.at(toft_home(), name)


def jobs(name: str = "acme") -> list[JobRecord]:
    """The jobs recorded as running."""
    catalog = SessionsCatalog.existing(tenant(name))
    if catalog is None:
        return []
    with catalog:
        return catalog.running_jobs()


def files(scope: str = "raw", name: str = "acme") -> dict[str, str]:
    """The scope's files: each one's path in it, and what it holds."""
    root = tenant(name).root / FILES / scope
    found = (p for p in root.rglob("*") if p.is_file())
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in found}


def left_in_temp(name: str = "acme") -> tuple[list[str], list[str]]:
    """The temp scopes there are, by folder and by row."""
    root = tenant(name).temp / SCOPES
    with StorageCatalog.for_tenant(tenant(name)) as catalog:
        return sorted(os.listdir(root)), [row.name for row in catalog.temps()]


NOTHING: tuple[list[str], list[str]] = ([], [])


def codes(run: dict[str, Any]) -> list[str]:
    return [e["code"] for e in run["result"]["errors"]]


def other_session() -> Dispatcher:
    """Another session's Dispatcher in acme, with a stand-in for the runtimes module."""
    d = Dispatcher(tenant(), {}, NullRunStore())
    for spec in (STORAGE, SESSIONS, RUNTIMES):
        d.register(spec)
    return d


def by_runtimes(d: Dispatcher, operation: str, **params: Any) -> ExecutionResult:
    """`operation` as the runtimes module's child call: one step of its work."""
    return ok(by(d, "runtimes", operation, **params))


# -- a real kernel, killed -----------------------------------------------------------------------


def until(done: Callable[[], Any], what: str) -> Any:
    deadline = time.monotonic() + WAIT_S
    while not (found := done()):
        assert time.monotonic() < deadline, what
        time.sleep(0.05)
    return found


@pytest.fixture
def half_way(create, process_watch) -> Callable[..., tuple[Kernel, JobRecord]]:
    """`half_way(tenant="acme", **params)`: a kernel in another process, and its `echo.stage`
    job with these params, which has staged its files and waits to be let go (`let_go`)."""
    create("acme")
    for name in ("acme", "personal"):
        with session(name) as s:
            ok(s.dispatch("storage.create", scope="raw", classification="internal"))

    def start(*, tenant: str = "acme", **params: Any) -> tuple[Kernel, JobRecord]:
        kernel = Kernel(process_watch, "echo.stage", tenant=tenant, seconds=WAIT_S, **params)

        def ready() -> list[JobRecord]:
            assert kernel.said is None, kernel.said
            return [j for j in jobs(tenant) if (Path(j.temp_folder) / "ready").exists()]

        (job,) = until(ready, "the job never got half way")
        process_watch(job.pid)
        return kernel, job

    return start


def let_go(job: JobRecord) -> None:
    (Path(job.temp_folder) / "go").touch()


def kill(kernel: Kernel, job: JobRecord) -> None:
    """Kill the kernel, then let the job it left run to its end."""
    kernel.kill()
    assert liveness(job.main) is Liveness.GONE
    assert liveness(job.worker) is Liveness.RUNNING  # it outlives its kernel
    let_go(job)
    until(lambda: liveness(job.worker) is Liveness.GONE, "the job never ended")


def run_of(s: Session, job: JobRecord) -> dict[str, Any]:
    """The job's run, once a session finished the job (each call of `s` tries)."""

    def finished() -> dict[str, Any] | None:
        report = dict(ok(s.dispatch("runs.show", run_id=job.run_id)).report)
        return report if report["status"] not in ("running", "interrupted") else None

    return until(finished, "the job was never finished")


def test_a_killed_kernel_s_file_reaches_its_scope(half_way):
    kernel, job = half_way(to_scope="raw", to_dir="in", to_name="a.txt", text="kept")
    kill(kernel, job)
    with session() as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("success", [])
        assert files() == {"in/a.txt": "kept"}
        assert left_in_temp() == NOTHING  # while the session is open: no sweep was needed
        live = ok(s.dispatch("echo.stage", to_scope="raw", to_dir="in", to_name="b.txt"))
        kept = dict(ok(s.dispatch("runs.show", run_id=live.run_id)).report)
        # what history keeps of it is what it keeps of a live job's run
        assert run["result"]["report"].keys() == kept["result"]["report"].keys()
        assert run["children"][-1]["operation"] == kept["children"][-1]["operation"]
        assert run["children"][-1]["operation"] == "storage.write_file"


def test_a_killed_kernel_s_folder_of_files_reaches_its_scope(half_way):
    """`storage.write_files`, one write of a staged folder."""
    kernel, job = half_way(to_scope="raw", to_name="a.txt", text="kept", folder=True)
    kill(kernel, job)
    with session() as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("success", [])
        assert files() == {"a.txt": "kept", "second.txt": "kept"}
        assert left_in_temp() == NOTHING


def test_a_killed_kernel_of_personal_s_leaves_its_file_to_personal_s_next_session(half_way):
    kernel, job = half_way(tenant="personal", to_scope="raw", to_name="a.txt", text="kept")
    kill(kernel, job)
    with session() as s:  # a tenant's session, though it reads personal, never finishes it
        ok(s.personal.dispatch("storage.show", scope="raw"))
        assert files(name="personal") == {} and jobs("personal")
    with session("personal") as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("success", [])
        assert files(name="personal") == {"a.txt": "kept"} and files() == {}
        assert left_in_temp("personal") == NOTHING


def test_a_live_kernel_s_job_and_temp_scope_are_never_taken(half_way):
    """Another session opens, calls and closes (it sweeps and collects) as the job runs and
    as it ends: the kernel takes its own job's result, and moves its file itself."""
    kernel, job = half_way(to_scope="raw", to_name="a.txt", text="kept")
    with session() as s:
        ok(s.dispatch("storage.show", scope="raw"))
        assert [j.ticket_id for j in jobs()] == [job.ticket_id]
        assert Path(job.temp_folder).is_dir() and files() == {}
        let_go(job)
        said = until(lambda: kernel.said, "the kernel never ended its call")
        assert '["success", []]' in said
        assert files() == {"a.txt": "kept"}


# -- judged as a live job's would have been --------------------------------------------------------


@pytest.fixture
def s() -> Iterator[Session]:
    """A session whose tenant has a scope for the job's files, `raw` (internal). The kernels
    killed, and the sessions that finish their jobs, are others in the same tenant."""
    with inline_session("acme", modules=(toft_echo.MODULE,)) as opened:
        ok(opened.dispatch("storage.create", scope="raw", classification="internal"))
        yield opened


def left(s: Session, **params: Any) -> str:
    params = {"to_scope": "raw", "to_name": "a.txt", "text": "the job's", **params}
    return killed_mid_job(s, "echo.stage", **params)


def folder_left() -> Path:
    """The temp scope of the one job left."""
    (job,) = jobs()
    return Path(job.temp_folder)


def shown(s: Session, run_id: str) -> dict[str, Any]:
    return dict(ok(s.dispatch("runs.show", run_id=run_id)).report)


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file stops no deletion")
def test_an_open_file_that_a_job_left_holds_up_no_start(s, no_time):
    """Its end is told, its files are in their scope, and what stays of it is the next sweep's."""
    run_id = left(s)
    with (folder_left() / "log.txt").open("w"), session() as later:
        assert shown(later, run_id)["status"] == "success"
        assert no_time.waited == 0 and left_in_temp() != NOTHING
    with session():
        assert left_in_temp() == NOTHING


def test_its_report_lists_the_file_as_a_live_job_s_does(s):
    run_id = left(s, to_dir="in")
    (collected,) = finish_left_jobs(s)
    live = ok(s.dispatch("echo.stage", to_scope="raw", to_dir="live", to_name="a.txt", text="b"))
    (row,), (other,) = collected["files"], live.report["files"]
    assert (collected["run_id"], collected["status"]) == (run_id, "success")
    assert row.keys() == other.keys()
    assert (row["to_scope"], row["to_dir"], row["to_name"], row["action"], row["size"]) == (
        "raw", "in", "a.txt", "written", len("the job's"),
    )  # fmt: skip
    assert files()["in/a.txt"] == "the job's"
    assert left_in_temp() == NOTHING and jobs() == []
    assert finish_left_jobs(s) == []  # once


@pytest.mark.parametrize("folder", [False, True])
@pytest.mark.parametrize(
    ("if_exists", "status", "problem", "holds"),
    [
        ("fail", "partial", ["FILE_EXISTS"], "made meanwhile"),
        ("skip", "success", [], "made meanwhile"),
        ("overwrite", "success", [], "the job's"),
    ],
)
def test_a_file_made_meanwhile_is_ruled_by_if_exists_then(
    s, folder, if_exists, status, problem, holds
):
    run_id = left(s, if_exists=if_exists, folder=folder)
    ok(s.dispatch("storage.write_file", b"made meanwhile", scope="raw", path="a.txt"))
    (collected,) = finish_left_jobs(s)
    assert (collected["status"], codes(shown(s, run_id))) == (status, problem)
    assert files()["a.txt"] == holds
    assert left_in_temp() == NOTHING


def test_the_files_level_is_held_to_the_scope_s_then(s):
    """The level the plan gave the file still counts: the scope was brought below it
    meanwhile."""
    run_id = left(s, level="internal")
    ok(s.dispatch("storage.mark", scope="raw", classification="public"))
    (collected,) = finish_left_jobs(s)
    assert (collected["status"], codes(shown(s, run_id))) == ("partial", ["CLASSIFICATION_BLOCKED"])
    assert files() == {} and left_in_temp() == NOTHING


def test_a_scope_whose_folder_was_deleted_meanwhile_is_refused_as_a_live_call_is(s):
    run_id = left(s)
    shutil.rmtree(tenant().root / FILES / "raw")
    finish_left_jobs(s)
    run = shown(s, run_id)
    assert (run["status"], codes(run)) == ("partial", ["SCOPE_FOLDER_MISSING"])
    live = s.dispatch("echo.stage", to_scope="raw", to_name="b.txt", text="b")
    assert [e.code for e in live.errors] == ["SCOPE_FOLDER_MISSING"]
    assert left_in_temp() == NOTHING and jobs() == []


@pytest.mark.parametrize("scope", ["sec", "<redacted>c"])
def test_a_write_the_plan_never_granted_is_still_refused(s, scope):
    """What the worker keeps is held against the grant record: a result changed to write
    under another name than the plan's is NOT_GRANTED, though the file is staged."""
    run_id = left(s)
    kept = folder_left() / RESULT_FILE
    raw = kept.read_bytes()
    assert b'"raw"' in raw
    ok(s.dispatch("storage.create", scope="sec", classification="internal"))
    kept.write_bytes(raw.replace(b'"scope":"raw"', f'"scope":"{scope}"'.encode()))
    assert kept.read_bytes() != raw
    (collected,) = finish_left_jobs(s)
    assert (collected["status"], codes(shown(s, run_id))) == ("partial", ["NOT_GRANTED"])
    assert files() == {} and files("sec") == {} and left_in_temp() == NOTHING


# -- what a hostile or broken worker leaves -------------------------------------------------------


def staged_file(folder: Path) -> Path:
    (found,) = [p for p in folder.iterdir() if p.name not in (RESULT_FILE, LOG_FILE)]
    return found


@pytest.fixture
def outside(tmp_path) -> Path:
    """A folder outside the tenant, with a file named as the job's staged one is."""
    folder = tmp_path / "outside"
    folder.mkdir()
    return folder


def test_a_staged_file_swapped_for_a_hard_link_or_a_link_gets_no_further(s, outside, link):
    for swap, refused in (("hard link", "HARD_LINKED_FILE"), ("a link", "NOT_GRANTED")):
        run_id = left(s)
        staged = staged_file(folder_left())
        theirs = outside / staged.name
        theirs.write_bytes(b"not the job's")
        staged.unlink()
        if swap == "hard link":
            os.link(theirs, staged)
        else:
            link(staged, outside)
        (collected,) = finish_left_jobs(s)
        run = shown(s, run_id)
        assert (collected["status"], codes(run)) == ("partial", [refused])
        assert files() == {}
        assert theirs.read_bytes() == b"not the job's"  # and what it led to is untouched
        assert left_in_temp() == NOTHING


@pytest.mark.parametrize("where", ["outside", "another session's temp scope"])
def test_a_temp_scope_swapped_for_a_link_gets_no_further(s, outside, link, link_kind, where):
    """The scope's own folder leads elsewhere, to a copy of all it held: no file is moved out
    of there, and only the link goes."""
    run_id = left(s)
    folder = folder_left()
    with other_session() as other:
        there = outside
        if where != "outside":
            made = by_runtimes(
                other, "storage.temp_create", purpose="a call", session=other.session_id
            )
            there = Path(made.report["path"])
        for name in os.listdir(folder):
            shutil.copy2(folder / name, there / name)
        shutil.rmtree(folder)
        link(folder, there, link_kind)
        kept = sorted(os.listdir(there))
        (collected,) = finish_left_jobs(s)
        assert (collected["status"], codes(shown(s, run_id))) == ("partial", ["NOT_STAGED"])
        assert files() == {} and sorted(os.listdir(there)) == kept
        assert not os.path.lexists(folder)


# -- what the owner is told ----------------------------------------------------------------------


def test_a_session_says_which_job_it_finished_and_where_its_files_are(box, capsys, monkeypatch):
    monkeypatch.setattr(finishing, "SLOW_S", 600)  # however slow this machine is
    kept = {"to_scope": "raw", "to_dir": "kept", "if_exists": "skip"}
    killed_mid_job(box, "remote.download", name="*.csv", **kept)
    run_id = killed_mid_job(box, "remote.download", name="*.csv", to_scope="raw", to_dir="in")
    for folder in ("kept", "in"):  # made meanwhile
        ok(box.dispatch("storage.write_file", b"mine", scope="raw", path=f"{folder}/b.csv"))
    capsys.readouterr()
    with session():
        out, err = capsys.readouterr()
    assert (out, err.splitlines()) == (
        "",
        [
            "toft: finished remote.download, left by a session that is gone: 1 file in raw:kept, "
            "1 file there already, kept",
            "toft: warning: remote.download, left by a session that is gone, ended partial "
            f"(1 file in raw:in). See why: toft runs show {run_id}",
        ],
    )


def test_a_command_says_it_on_stderr_and_its_json_stays_json(s, capsys):
    left(s)
    capsys.readouterr()
    assert main(["--tenant", "acme", "storage", "list", "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["status"] == "success"
    assert "toft: finished echo.stage" in err and "1 file in raw" in err


def test_a_session_that_takes_long_to_finish_a_job_says_what_it_does(s, capsys, monkeypatch):
    left(s)
    monkeypatch.setattr(finishing, "SLOW_S", 0.01)
    said: list[str] = []

    def as_it_moves(_: str, name: str) -> None:
        if name == "a.txt":
            said.append(until(lambda: capsys.readouterr().err, "it said nothing"))

    on_each_move(monkeypatch, as_it_moves)
    with session():
        assert said == [f"{finishing.working('echo.stage')}\n"]
        assert "toft: finished echo.stage" in capsys.readouterr().err


@pytest.mark.parametrize("what", ["a folder", "read-only"])
def test_a_job_whose_temp_scope_can_t_be_had_waits_and_is_told_of(s, caplog, what):
    """The lock file of the session that is gone can't be used. The job waits, the next one is
    finished, the debug log and both doctors say why; once the file is gone the job is
    finished too."""
    waits = left(s, to_name="waits.txt")
    with StorageCatalog.for_tenant(tenant()) as catalog:
        (owner,) = [row.session_id for row in catalog.temps()]
    lock = tenant().temp / "sessions" / f"{owner}.lock"
    lock.mkdir() if what == "a folder" else lock.touch()
    lock.chmod(0o500 if what == "a folder" else 0o400)
    left(s, to_name="b.txt")
    with caplog.at_level(logging.DEBUG, "toft.session"), session():
        assert files() == {"b.txt": "the job's"} and [j.run_id for j in jobs()] == [waits]
    (said,) = [m for m in caplog.messages if "TEMP_LOCK_FAILED" in m]
    assert waits in said and f"temp/sessions/{lock.name}" in said
    notes = ok(s.dispatch("sessions.doctor")).report["notes"]
    (note,) = [n for n in notes if n["code"] == "JOB_NOT_FINISHED"]
    assert waits in note["message"] and "toft storage doctor" in note["hint"]
    assert not [n for n in notes if n["code"] == "JOB_UNHELD"]  # which says that it runs on
    (found,) = ok(s.dispatch("storage.doctor")).warnings
    assert found.code == "TEMP_LOCK_FAILED" and f"temp/sessions/{lock.name}" in found.message
    lock.chmod(0o700)
    lock.rmdir() if what == "a folder" else lock.unlink()
    with session():
        assert files() == {"b.txt": "the job's", "waits.txt": "the job's"} and jobs() == []
    assert not ok(s.dispatch("storage.doctor")).warnings


def test_one_job_that_cannot_be_finished_whole_stops_no_other(s):
    broken = left(s, to_name="broken.txt")
    staged_file(folder_left()).unlink()
    fine = left(s, to_name="fine.txt")
    done = {row["run_id"]: row["status"] for row in finish_left_jobs(s)}
    assert done == {broken: "partial", fine: "success"}
    assert files() == {"fine.txt": "the job's"} and left_in_temp() == NOTHING


# -- in a tenant that was archived meanwhile -------------------------------------------------------


def unchanged(run_id: str) -> None:
    """The job is as its worker left it: its record, its temp scope with the staged file."""
    (job,) = jobs()
    assert (job.run_id, job.tries) == (run_id, 0)
    assert staged_file(Path(job.temp_folder)).read_text(encoding="utf-8") == "the job's"
    assert len(left_in_temp()[0]) == len(left_in_temp()[1]) == 1 and files() == {}


def test_a_job_that_ended_waits_in_an_archived_tenant_and_is_collected_once_it_is_back(s, capfd):
    run_id = left(s)
    s.close()
    tenant_command("tenant.archive", name="acme", warns=["JOBS_WAIT"])
    capfd.readouterr()
    for _ in range(2):  # each session says it, once however many calls it makes
        with session() as archived:
            for _ in range(2):
                ok(archived.dispatch("storage.list"))
            run = shown(archived, run_id)
        said = capfd.readouterr().err
        assert said.count("toft tenant unarchive acme") == said.count("toft:") == 1
        assert "1 job has ended" in said
        assert run["result"] is None and run["finished_at"] is None
        unchanged(run_id)
    tenant_command("tenant.unarchive", name="acme")
    with session() as back:
        assert files() == {"a.txt": "the job's"}
        assert shown(back, run_id)["status"] == "success"
    assert "finished echo.stage" in capfd.readouterr().err
    assert left_in_temp() == NOTHING and jobs() == []


def test_nothing_that_tidies_up_takes_a_job_that_waits(s, monkeypatch, capsys):
    """A sweep, and every doctor, a month after."""
    run_id = left(s)
    s.close()
    tenant_command("tenant.archive", name="acme", warns=["JOBS_WAIT"])
    long_after = sessions_catalog.now() + timedelta(days=30)
    monkeypatch.setattr(sessions_catalog, "now", lambda: long_after)
    with session() as archived:
        ok(archived.dispatch("sessions.doctor"))
        assert not ok(archived.dispatch("storage.doctor")).warnings
    capsys.readouterr()
    main(["--tenant", "acme", "doctor"])
    found = [line for line in capsys.readouterr().out.splitlines() if line.endswith(": found")]
    assert found == ["backup.doctor: found"]  # nothing backed it up before it was archived
    unchanged(run_id)


def test_the_doctor_says_that_it_waits_and_for_what(s):
    run_id = left(s)
    s.close()
    tenant_command("tenant.archive", name="acme", warns=["JOBS_WAIT"])
    with session() as archived:
        notes = ok(archived.dispatch("sessions.doctor")).report["notes"]
        (note,) = [n for n in notes if n["code"] == "JOB_NOT_FINISHED"]
        assert run_id in note["message"] and "toft tenant unarchive acme" in note["hint"]
        waiting = ok(archived.dispatch("sessions.waiting_jobs")).report["jobs"]
        assert waiting == [{"run_id": run_id, "operation": "echo.stage", "environment": None}]
        log = ok(archived.dispatch("runs.log", run_id=run_id)).report
        assert "still running" not in log["note"] and "ended" in log["note"]
    tenant_command("tenant.unarchive", name="acme")
    with session() as back:
        assert ok(back.dispatch("sessions.waiting_jobs")).report["jobs"] == []


def test_a_job_that_runs_on_as_its_tenant_is_archived_waits_too(half_way):
    """Its kernel is gone, and the tenant is archived before the job is at its end."""
    kernel, job = half_way(to_scope="raw", to_name="a.txt", text="kept")
    kernel.kill()
    done = tenant_command("tenant.archive", name="acme", warns=["RUNS_GO_ON"])
    assert (done.report["running"], done.report["waiting"]) == (1, 0)
    let_go(job)
    until(lambda: liveness(job.worker) is Liveness.GONE, "the job never ended")
    with session() as archived:  # nor does it go with the session that started it
        ok(archived.dispatch("sessions.finish", token=job.session))
        assert files() == {} and [j.run_id for j in jobs()] == [job.run_id]
    assert Path(job.temp_folder).is_dir()
    tenant_command("tenant.unarchive", name="acme")
    with session() as back:
        assert run_of(back, job)["status"] == "success" and files() == {"a.txt": "kept"}
    assert left_in_temp() == NOTHING


# -- one session finishes it, whole or not at all --------------------------------------------------


def test_sessions_that_finish_it_at_the_same_time_write_it_once(s, monkeypatch):
    """Each of four sessions finds the job; one has it, and writes its file once."""
    moved: list[str] = []
    on_each_move(monkeypatch, lambda _, name: moved.append(name))
    runs = [left(s, to_name=f"{n}.txt") for n in range(3)]
    start = threading.Barrier(4)

    def finish() -> list[str]:
        start.wait(WAIT_S)
        return [row["run_id"] for row in finish_left_jobs(s)]

    with ThreadPoolExecutor(4) as threads:
        sessions = [threads.submit(finish) for _ in range(4)]
    done = [run for each in sessions for run in each.result()]  # what a thread raised, raised
    done += [row["run_id"] for row in finish_left_jobs(s)]  # one a session left to another
    assert sorted(done) == sorted(runs)
    assert sorted(name for name in moved if name.endswith(".txt")) == ["0.txt", "1.txt", "2.txt"]
    assert files() == {f"{n}.txt": "the job's" for n in range(3)}
    assert left_in_temp() == NOTHING and jobs() == []


def test_calls_on_threads_of_one_session_finish_it_once(create, monkeypatch):
    """Each call collects first, and a temp scope the session took over is its own on every
    thread: one of them finishes the job, and no call fails for it."""
    moved: list[str] = []
    on_each_move(monkeypatch, lambda _, name: moved.append(name))
    create("acme")
    with inline_session("acme", modules=(toft_echo.MODULE,)) as kernels, session() as s:
        ok(s.dispatch("storage.create", scope="raw", classification="internal"))
        run_id = left(kernels)
        start = threading.Barrier(4)
        results: list[ExecutionResult] = []

        def call() -> None:
            start.wait()
            results.append(s.dispatch("storage.show", scope="raw"))

        threads = [threading.Thread(target=call) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT_S)
        assert [r.status.value for r in results] == ["success"] * 4
        assert shown(s, run_id)["status"] == "success"
        assert files() == {"a.txt": "the job's"} and moved.count("a.txt") == 1
        assert left_in_temp() == NOTHING


def test_a_sweep_as_the_file_is_moved_keeps_the_temp_scope(s, monkeypatch):
    """The job counts as running until its files are in place, and its temp scope is an open
    session's by then: either keeps it."""
    left(s)
    swept: list[dict[str, Any]] = []

    def sweep(_: str, name: str) -> None:
        if name == "a.txt" and not swept:
            assert len(jobs()) == 1
            with other_session() as other:
                swept.append(a_sweep(other))

    on_each_move(monkeypatch, sweep)
    (collected,) = finish_left_jobs(s)
    assert [(w["discarded"], w["left"]) for w in swept] == [([], [])]
    assert collected["status"] == "success" and files() == {"a.txt": "the job's"}


def a_sweep(d: Dispatcher) -> dict[str, Any]:
    done = d.session_call("storage.temp_sweep", session=d.session_id, closing=True)
    return dict(ok(done).report)


def test_a_session_that_dies_before_it_takes_the_end_leaves_the_job_to_the_next(s):
    """It had the temp scope already: while it is open no other session finishes the job, or
    ends its run without its files; then the next one takes the scope over in turn, and a
    sweep between the two keeps it, as the job still counts as running."""
    run_id = left(s)
    with other_session() as dies:
        taken = by_runtimes(dies, "storage.temp_take_over", scope=folder_left().name)
        assert taken.report["taken"] is True
        assert finish_left_jobs(s) == []
        assert [j.run_id for j in jobs()] == [run_id] and files() == {}
    with other_session() as other:
        assert a_sweep(other)["discarded"] == []
    (collected,) = finish_left_jobs(s)
    assert collected["status"] == "success" and files() == {"a.txt": "the job's"}
    assert left_in_temp() == NOTHING


def test_a_session_killed_as_it_moves_the_files_is_carried_on_by_the_next(s, process_watch):
    """A real process, killed after the first of two files: that one is there once, and the
    next session moves the other."""
    run_id = left(s, folder=True)
    collector_killed_before("second.txt", process_watch)
    assert files() == {"a.txt": "the job's"} and [j.run_id for j in jobs()] == [run_id]
    ok(s.dispatch("storage.write_file", b"mine", scope="raw", path="a.txt", if_exists="overwrite"))
    with session() as after:
        assert files() == {"a.txt": "mine", "second.txt": "the job's"}  # none written again
        assert shown(after, run_id)["status"] == "success"
        assert left_in_temp() == NOTHING and jobs() == []


@pytest.fixture
def box() -> Iterator[Session]:
    """A session with a plugin whose download is one write per file, two of them."""
    remote = RemoteBox()
    remote.files = {"a.csv": b"one", "b.csv": b"two"}
    with inline_session("acme", modules=(remote.module, toft_echo.MODULE)) as opened:
        ok(opened.dispatch("storage.create", scope="raw", classification="internal"))
        yield opened


DOWNLOAD = ("remote.download", {"name": "*.csv"}, {"a.csv": "one", "b.csv": "two"})
FOLDER = ("echo.stage", {"folder": True, "to_name": "a.txt", "text": "x"},
          {"a.txt": "x", "second.txt": "x"})  # fmt: skip


@pytest.mark.parametrize(
    ("ends", "left_by"),
    [(dying, DOWNLOAD), (dying, FOLDER), (stopped, FOLDER), (pressed, FOLDER)],
    ids=[
        "killed, a write for each file",
        "killed, one of a folder",
        "stopped, one of a folder",
        "Ctrl-C three times, one of a folder",
    ],
)
def test_a_session_that_ends_at_any_step_is_carried_on_by_the_next(box, ends, left_by):
    """Wherever it was killed, or stopped with Ctrl-C, the next session finishes the job: each
    file is in place, none was refused as there already, and the run says how the job ended."""
    operation, params, expected = left_by
    at, died = 0, True
    while died:
        at += 1
        ok(box.dispatch("storage.create", scope=f"s{at}", classification="internal"))
        run_id = killed_mid_job(box, operation, to_scope=f"s{at}", **params)
        died = False
        with ends(at) as steps:
            try:
                finish_left_jobs(box)
            except (Died, KeyboardInterrupt):
                died = True
        finish_left_jobs(box)
        run, where = shown(box, run_id), f"step {at}: {steps[at - 1] if died else 'none'}"
        assert (run["status"], run["result"] and codes(run)) == ("success", []), where
        assert files(f"s{at}") == expected, where
        assert jobs() == [] and finish_left_jobs(box) == [], where
        with other_session() as other:  # one that dies as it discards leaves it to a sweep
            a_sweep(other)
        assert left_in_temp() == NOTHING, where
    assert at > 12


def ends_at(monkeypatch, name: str, how: type[BaseException], times: int | None = None) -> None:
    """The session ends with `how` as a file is moved to `name`: each time, or the first
    `times`."""
    ended: list[str] = []

    def end(_: str, target: str) -> None:
        if target == name and (times is None or len(ended) < times):
            ended.append(target)
            raise how

    on_each_move(monkeypatch, end)


def test_ctrl_c_as_a_session_opens_leaves_the_job_to_the_next(s, monkeypatch):
    """The session that never opened lets go of all it had: in the same process, the next one
    finishes the job, and none is listed for the one before."""
    run_id = left(s, folder=True)
    ends_at(monkeypatch, "second.txt", KeyboardInterrupt, times=1)
    with pytest.raises(KeyboardInterrupt):
        session()
    assert files() == {"a.txt": "the job's"}
    with session() as after:
        assert files() == {"a.txt": "the job's", "second.txt": "the job's"}
        assert shown(after, run_id)["status"] == "success"
        assert left_in_temp() == NOTHING and jobs() == []
        listed = ok(after.dispatch("sessions.list")).report["sessions"]
        assert {row["token"] for row in listed} == {after.token, s.token}


def test_more_presses_as_a_session_opens_leave_the_job_whole_and_no_session(s, monkeypatch):
    """One at every step after the first, as it closes its record and lets go too."""
    run_id = left(s, folder=True)
    came: list[str] = []

    def press(_: str, target: str) -> None:
        if target == "second.txt" and not came:
            came.append(target)
            signal.raise_signal(signal.SIGINT)

    on_each_move(monkeypatch, press)
    with ctrl_c_at(lambda: bool(came)) as got:
        session()
    assert got.stopped and len(got.pressed) > 100
    with session() as after:
        assert files() == {"a.txt": "the job's", "second.txt": "the job's"}
        assert shown(after, run_id)["status"] == "success"
        assert left_in_temp() == NOTHING and jobs() == []
        listed = ok(after.dispatch("sessions.list")).report["sessions"]
        assert {row["token"] for row in listed} == {after.token, s.token}


def test_ctrl_c_in_a_call_leaves_the_job_to_the_session_s_next_one(s, monkeypatch):
    with session() as opened:
        run_id = left(s, folder=True)
        ends_at(monkeypatch, "second.txt", KeyboardInterrupt, times=1)
        with pytest.raises(KeyboardInterrupt):
            opened.dispatch("storage.show", scope="raw")
        assert files() == {"a.txt": "the job's"}
        assert shown(opened, run_id)["status"] == "success"
        assert files() == {"a.txt": "the job's", "second.txt": "the job's"}
        assert left_in_temp() == NOTHING and jobs() == []


class _Applies(testing._LeftJobs):
    """A kernel that has its job's result too: it took the job's end, and applies what the job
    asked for as main does, until `dies` ends it."""

    dies: Callable[[], contextlib.AbstractContextManager[Any]]

    def send(self, ticket: Ticket, value: Any) -> tuple[RuntimeResult, Any]:
        result, given = super().send(ticket, value)
        self.result = (ticket, result)
        return result, given

    def execute(self, call: RuntimeCall) -> Outcome:
        done = super().execute(call)
        ticket, result = self.result
        with contextlib.suppress(Died, KeyboardInterrupt), type(self).dies():
            assert take_end(self.context, ticket.ticket_id, "done")
            keep = keep_effects(self.context, ticket.ticket_id)
            apply_result(self.context, ticket, result, Progress({}, keep))
        return done


def killed_as_it_applied(s: Session, dies: Callable[[], Any], operation: str, **params: Any) -> str:
    """`killed_mid_job`, of a kernel that lived until `dies` ended it. The run's id."""
    applies = type("_AppliesUntil", (_Applies,), {"dies": staticmethod(dies)})
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(testing, "_LeftJobs", applies)
        return killed_mid_job(s, operation, **params)


@pytest.mark.parametrize("part", [2, 100])
@pytest.mark.parametrize("ends", [dying, stopped], ids=["killed", "Ctrl-C"])
def test_a_kernel_that_ends_as_it_writes_a_job_s_files_is_carried_on(box, monkeypatch, ends, part):
    """Wherever it was: what it had moved is told as written and never written again, the rest is
    moved now, and the next session's own death in the middle of it changes nothing."""
    monkeypatch.setattr(apply, "PART", part)
    box_files = {f"{n}.csv": f"{n}" for n in range(3)}
    remote = next(m for m in box._specs if m.name == "remote")
    remote.handlers[0].box.files = {name: text.encode() for name, text in box_files.items()}
    at, whole = 0, False
    while not whole:
        at += 1
        ok(box.dispatch("storage.create", scope=f"s{at}", classification="internal"))
        seen: list[list[str]] = []

        def dies(at: int = at, seen: list[list[str]] = seen) -> Any:
            return _watched(ends(at), seen)

        run_id = killed_as_it_applied(box, dies, "remote.download", name="*.csv", to_scope=f"s{at}")
        (steps,) = seen
        whole = len(steps) < at
        there = files(f"s{at}")
        with contextlib.suppress(Died), dying(6):
            finish_left_jobs(box)
        finish_left_jobs(box)
        run, where = shown(box, run_id), f"step {at}: {'none' if whole else steps[at - 1]}"
        assert (run["status"], codes(run)) == ("success", []), where
        assert files(f"s{at}") == box_files and there.items() <= box_files.items(), where
        assert jobs() == [] and finish_left_jobs(box) == [], where
        with other_session() as other:
            a_sweep(other)
        assert left_in_temp() == NOTHING, where
    assert at > 8


@contextlib.contextmanager
def _watched(ending: Any, seen: list[list[str]]) -> Iterator[None]:
    with ending as steps:
        seen.append(steps)
        yield


def test_the_owner_s_change_to_a_file_the_dead_kernel_wrote_stays(box):
    """It wrote the file and died before it said so: the next session must not write it again."""

    def dies() -> Any:
        return dying_before("b.csv")

    run_id = killed_as_it_applied(box, dies, "remote.download", name="*.csv", to_scope="raw")
    assert files() == {"a.csv": "one"}
    ok(
        box.dispatch(
            "storage.write_file", b"mine", scope="raw", path="a.csv", if_exists="overwrite"
        )
    )
    (collected,) = finish_left_jobs(box)
    assert collected["status"] == "success" and codes(shown(box, run_id)) == []
    assert files() == {"a.csv": "mine", "b.csv": "two"}
    assert [(row["to_name"], row["action"]) for row in collected["files"]] == [
        ("a.csv", "written"), ("b.csv", "written"),
    ]  # fmt: skip


@contextlib.contextmanager
def dying_before(name: str) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patched:
        ends_at(patched, name, Died)
        yield


@contextlib.contextmanager
def not_kept_once() -> Iterator[None]:
    """What the job's first writes gave can't be kept: another program holds the catalog."""
    real, refused = SessionsCatalog.keep_effects, []

    def keep(self: SessionsCatalog, *given: Any) -> None:
        if not refused:
            refused.append(given)
            raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "held")
        real(self, *given)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(SessionsCatalog, "keep_effects", keep)
        yield


@pytest.mark.parametrize("size", [100, 25], ids=["parts of two files", "parts of 25 bytes"])
@pytest.mark.parametrize("last", ["2.csv", "3.csv", "4.csv", "5.csv"])
def test_files_whose_end_was_not_kept_are_found_when_the_kernel_dies_too(
    box, monkeypatch, last, size
):
    """Both at once: history of the first part is lost, and the kernel is killed in a later one."""
    monkeypatch.setattr(apply, "PART", 2 if size == 100 else 100)
    monkeypatch.setattr(apply, "PART_BYTES", size)
    whole = {f"{n}.csv": f"{n}" * 10 for n in range(6)}
    remote = next(m for m in box._specs if m.name == "remote")
    remote.handlers[0].box.files = {name: text.encode() for name, text in whole.items()}

    @contextlib.contextmanager
    def dies() -> Iterator[None]:
        with not_kept_once(), dying_before(last):
            yield

    run_id = killed_as_it_applied(box, dies, "remote.download", name="*.csv", to_scope="raw")
    assert files() == {name: text for name, text in whole.items() if name < last}
    (collected,) = finish_left_jobs(box)
    assert (collected["status"], codes(shown(box, run_id))) == ("success", [])
    assert [(row["to_name"], row["action"]) for row in collected["files"]] == [
        (name, "written") for name in whole
    ]
    assert files() == whole


def test_a_job_that_ends_each_session_that_finishes_it_is_given_up(box, monkeypatch):
    """Its first file is there; the write of its second kills each session. After a few it is
    not tried again: the run ends with what is missing, and no later session has the job."""
    ok(box.dispatch("storage.create", scope="in", classification="internal"))
    run_id = killed_mid_job(box, "remote.download", name="*.csv", to_scope="in", to_dir="d")
    ends_at(monkeypatch, "b.csv", Died)
    tries = 0
    while jobs():
        tries += 1
        with contextlib.suppress(Died):
            finish_left_jobs(box)
    run = shown(box, run_id)
    assert (run["status"], codes(run)) == ("partial", ["EFFECTS_GIVEN_UP"])
    (error,) = run["result"]["errors"]
    assert "in:d/b.csv" in error["message"] and "a.csv" not in error["message"]
    assert files("in") == {"d/a.csv": "one"}
    # the first wrote both as one part and died before it told of either; the second told of the
    # first file, and the count is of the sessions since a file was last told of
    assert tries == MAX_TRIES + 2
    assert finish_left_jobs(box) == []


def test_a_job_a_session_began_to_finish_is_not_cancelled(s, monkeypatch):
    """What it moved stays, so its run can't end as cancelled: it is finished."""
    run_id = left(s, folder=True)
    ends_at(monkeypatch, "second.txt", KeyboardInterrupt, times=1)
    with pytest.raises(KeyboardInterrupt):
        finish_left_jobs(s)
    cancelled = s.dispatch("runs.cancel", run_id=run_id)
    assert [e.code for e in cancelled.errors] == ["NOT_A_RUNNING_JOB"]
    (collected,) = finish_left_jobs(s)
    assert collected["status"] == "success"
    assert files() == {"a.txt": "the job's", "second.txt": "the job's"}


def test_a_job_cancelled_as_a_session_takes_it_is_told_as_that(s, monkeypatch):
    """Cancelled between the takeover and its first step: nothing of it is written, what it
    staged is gone, and its run says it was cancelled, though whoever did is gone too."""
    run_id = left(s)
    take_over = temp.take_over

    def cancelled(*args: Any) -> bool:
        taken = take_over(*args)
        with SessionsCatalog.for_tenant(tenant()) as catalog:
            (job,) = catalog.running_jobs()
            assert catalog.job_ended(job.ticket_id, JobStatus.CANCELLED)
        return taken

    monkeypatch.setattr(temp, "take_over", cancelled)
    assert [j["status"] for j in finish_left_jobs(s)] == ["cancelled"]
    assert shown(s, run_id)["status"] == "cancelled"
    assert files() == {} and left_in_temp() == NOTHING
    assert finish_left_jobs(s) == []


def test_a_job_left_before_an_upgrade_is_finished_after_it(s):
    """Its catalogs are an older toft's: they are migrated, and the job is finished."""
    run_id = left(s)
    for name, version, undo in (
        (
            "sessions",
            3,
            "DROP INDEX jobs_untold; ALTER TABLE jobs DROP COLUMN told; "
            "ALTER TABLE jobs DROP COLUMN tries; DROP TABLE job_effects",
        ),
        (
            "storage",
            5,
            "DROP TABLE project_outdated; DROP TABLE project_made; DROP TABLE project_personal; "
            "ALTER TABLE scopes DROP COLUMN moving",
        ),
    ):
        with contextlib.closing(sqlite3.connect(tenant().catalog_path(name))) as con:
            con.executescript(f"{undo}; PRAGMA user_version = {version};")
    (collected,) = finish_left_jobs(s)
    assert (collected["run_id"], collected["status"]) == (run_id, "success")
    assert files() == {"a.txt": "the job's"} and left_in_temp() == NOTHING


def test_a_file_made_between_two_sessions_that_finish_a_folder_is_kept(s, monkeypatch):
    """The first moved one file of two; the other's place was taken since, and the call said
    `fail`: it is kept, and the run says so."""
    run_id = left(s, folder=True)
    ends_at(monkeypatch, "second.txt", KeyboardInterrupt, times=1)
    with pytest.raises(KeyboardInterrupt):
        finish_left_jobs(s)
    ok(s.dispatch("storage.write_file", b"made meanwhile", scope="raw", path="second.txt"))
    finish_left_jobs(s)
    run = shown(s, run_id)
    assert (run["status"], codes(run)) == ("partial", ["FILE_EXISTS"])
    assert files() == {"a.txt": "the job's", "second.txt": "made meanwhile"}
    assert left_in_temp() == NOTHING and jobs() == []
